-- Restore the original Bot actions without exposing credentials to service logins.
BEGIN;
GRANT USAGE ON SCHEMA da2_endpoint TO da2_catalog_owner,da2_principal_owner;
GRANT EXECUTE ON FUNCTION da2_endpoint.authorized_run() TO da2_catalog_owner,da2_principal_owner;
GRANT USAGE ON SCHEMA identity TO da2_principal_app;
GRANT SELECT(taiko_id,nickname) ON identity.taiko_manual_accounts TO da2_principal_app;
DROP POLICY IF EXISTS bot_manual_nickname ON identity.taiko_manual_accounts;
CREATE POLICY bot_manual_nickname ON identity.taiko_manual_accounts FOR SELECT TO da2_principal_app
 USING(session_user='taiko_bot' AND run_id=da2_endpoint.authorized_run()
 AND EXISTS(SELECT FROM principal.bind b WHERE b.qq=bot_identity_key
   AND b.id=taiko_id AND b.source='manual' AND b.run_id=taiko_manual_accounts.run_id));

GRANT SELECT,INSERT,UPDATE ON identity.taiko_qq_migration_codes TO da2_principal_app;
DROP POLICY IF EXISTS bot_qq_codes ON identity.taiko_qq_migration_codes;
CREATE POLICY bot_qq_codes ON identity.taiko_qq_migration_codes TO da2_principal_app
 USING(session_user='taiko_bot' AND run_id=da2_endpoint.authorized_run()
   AND run_id=current_setting('taiko.run_id')::uuid AND source_principal ~ '^onebot_v11:[1-9][0-9]{4,14}$');
GRANT UPDATE(configured_by_qq) ON principal.web_hiroba_credentials TO da2_principal_app;
DROP POLICY IF EXISTS bot_qq_transfer ON principal.web_hiroba_credentials;
CREATE POLICY bot_qq_transfer ON principal.web_hiroba_credentials AS RESTRICTIVE FOR UPDATE TO da2_principal_app
 USING(session_user='taiko_bot')
 WITH CHECK(EXISTS(SELECT FROM principal.bind b WHERE b.run_id=web_hiroba_credentials.run_id
  AND b.id=taiko_no AND b.qq=configured_by_qq AND b.source='hiroba'));

GRANT USAGE ON SCHEMA admin TO da2_catalog_owner,da2_principal_owner;
GRANT INSERT ON admin.web_admin_action_logs TO da2_catalog_owner,da2_principal_owner;
GRANT USAGE ON SEQUENCE admin.web_admin_action_logs_id_seq TO da2_catalog_owner,da2_principal_owner;
DROP POLICY IF EXISTS bot_action_log ON admin.web_admin_action_logs;
CREATE POLICY bot_action_log ON admin.web_admin_action_logs FOR INSERT TO da2_catalog_owner,da2_principal_owner
 WITH CHECK(session_user='taiko_bot' AND run_id=da2_endpoint.authorized_run() AND partition_key='runtime'
 AND actor_type='bot-user' AND source IN ('bot-tset','bot-cover','bot-qq-migration'));
GRANT INSERT,SELECT(run_id,ordinal) ON admin.alias_history TO da2_catalog_owner;
DROP POLICY IF EXISTS bot_alias_history ON admin.alias_history;
CREATE POLICY bot_alias_history ON admin.alias_history TO da2_catalog_owner
 USING(session_user='taiko_bot' AND run_id=da2_endpoint.authorized_run());

CREATE OR REPLACE FUNCTION principal.log_qq_migration(e jsonb) RETURNS void
 LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE r uuid:=da2_endpoint.authorized_run();
BEGIN
 IF session_user<>'taiko_bot' OR r IS NULL OR r IS DISTINCT FROM current_setting('taiko.run_id')::uuid
  OR coalesce(e->>'target_identity_key','') !~ '^(onebot_v11|qq_official):.+$'
  OR coalesce(e->>'legacy_qq_input','') !~ '^[1-9][0-9]{4,14}$'
  OR coalesce(e->>'status','') NOT IN ('success','denied','replayed') THEN RAISE EXCEPTION 'invalid migration receipt'; END IF;
 INSERT INTO admin.web_admin_action_logs(run_id,partition_key,actor_type,actor_id,source,target_type,target_key,action,extra_data,created_at)
 VALUES(r,'runtime','bot-user',e->>'target_identity_key','bot-qq-migration','binding',e->>'legacy_qq_input',e->>'status',e,now() AT TIME ZONE 'Asia/Shanghai');
END $$;
ALTER FUNCTION principal.log_qq_migration(jsonb) OWNER TO da2_principal_owner;
REVOKE ALL ON FUNCTION principal.log_qq_migration(jsonb) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION principal.log_qq_migration(jsonb) TO da2_principal_app;

CREATE OR REPLACE FUNCTION catalog.bot_cover_log(sid int, actor text, nickname text, extra jsonb) RETURNS void
 LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE r uuid:=da2_endpoint.authorized_run();
BEGIN
 IF session_user<>'taiko_bot' OR r IS NULL OR r IS DISTINCT FROM current_setting('taiko.run_id')::uuid
  OR coalesce(actor,'')='' OR NOT EXISTS(SELECT FROM catalog.item i WHERE i.run_id=r
    AND i.name='song_data.json' AND i.song_id=sid::text) THEN RAISE EXCEPTION 'invalid cover'; END IF;
 INSERT INTO admin.web_admin_action_logs(run_id,partition_key,actor_type,actor_id,actor_name,source,target_type,target_key,action,extra_data,created_at)
 VALUES(r,'runtime','bot-user',actor,nickname,'bot-cover','song-cover',sid::text,'create',extra,now() AT TIME ZONE 'Asia/Shanghai');
END $$;
ALTER FUNCTION catalog.bot_cover_log(int,text,text,jsonb) OWNER TO da2_catalog_owner;
REVOKE ALL ON FUNCTION catalog.bot_cover_log(int,text,text,jsonb) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION catalog.bot_cover_log(int,text,text,jsonb) TO da2_catalog_app;

CREATE OR REPLACE FUNCTION catalog.bot_add_alias(sid int,alias_text text,actor text,nickname text,gid text,gname text) RETURNS boolean
 LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE r uuid:=da2_endpoint.authorized_run(); meta jsonb; info jsonb; title text; seq int; data bytea; len int; logrow jsonb;
BEGIN
 IF session_user<>'taiko_bot' OR r IS NULL OR r IS DISTINCT FROM current_setting('taiko.run_id')::uuid
  OR coalesce(actor,'')='' OR coalesce(btrim(alias_text),'')='' THEN RAISE EXCEPTION 'invalid alias request'; END IF;
 SELECT attributes INTO STRICT meta FROM catalog.item WHERE run_id=r AND name='song_data.json' AND song_id=sid::text;
 title:=coalesce(nullif(meta->>'song_name_jp',''),meta->>'song_name');
 SELECT row_count INTO STRICT len FROM catalog.dataset WHERE run_id=r AND name='song_alias.json' FOR UPDATE;
 SELECT ordinal,attributes INTO seq,info FROM catalog.item
  WHERE run_id=r AND name='song_alias.json' AND song_id=sid::text ORDER BY ordinal LIMIT 1;
 IF seq IS NULL THEN
   seq:=len;
   info:=jsonb_build_object('id',sid,'song_name_jp',title,'aliases','[]'::jsonb);
 END IF;
 IF lower(coalesce(nullif(info->>'song_name_jp',''),title))=lower(alias_text)
  OR EXISTS(SELECT FROM jsonb_array_elements_text(info->'aliases') x WHERE lower(x)=lower(alias_text)) THEN
  RETURN false;
 END IF;
 info:=jsonb_set(info,'{aliases}',coalesce(info->'aliases','[]'::jsonb)||to_jsonb(alias_text));
 INSERT INTO catalog.item(run_id,name,ordinal,song_id,attributes) VALUES(r,'song_alias.json',seq,sid::text,info)
 ON CONFLICT(run_id,name,ordinal) DO UPDATE SET attributes=excluded.attributes;
 SELECT convert_to(jsonb_agg(attributes ORDER BY ordinal)::text,'UTF8'),count(*) INTO data,len
   FROM catalog.item WHERE run_id=r AND name='song_alias.json';
 UPDATE catalog.dataset SET original_bytes=data,digest=encode(sha256(data),'hex'),byte_size=octet_length(data),row_count=len
   WHERE run_id=r AND name='song_alias.json';
 PERFORM catalog.refresh_growth_model();
 logrow:=jsonb_build_object('time',to_char(now() AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS"Z"'),
   'action','add_alias','user_id',actor,'user_nickname',nickname,'group_id',gid,'group_name',gname,
   'song_id',sid::text,'song_title',title,'alias',alias_text);
 INSERT INTO admin.alias_history SELECT r,coalesce(max(ordinal)+1,0),logrow FROM admin.alias_history WHERE run_id=r;
 INSERT INTO admin.web_admin_action_logs(run_id,partition_key,actor_type,actor_id,actor_name,source,target_type,target_key,action,after_data,extra_data,created_at)
 VALUES(r,'runtime','bot-user',actor,nickname,'bot-tset','song-alias',sid::text||':'||alias_text,'create',
   jsonb_build_object('song_id',sid::text,'song_title',title,'alias',alias_text),jsonb_build_object('group_id',gid,'group_name',gname),
   now() AT TIME ZONE 'Asia/Shanghai');
 RETURN true;
END $$;
ALTER FUNCTION catalog.bot_add_alias(int,text,text,text,text,text) OWNER TO da2_catalog_owner;
REVOKE ALL ON FUNCTION catalog.bot_add_alias(int,text,text,text,text,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION catalog.bot_add_alias(int,text,text,text,text,text) TO da2_catalog_app;

CREATE OR REPLACE FUNCTION catalog.bot_arcade_cache(city text, payload jsonb) RETURNS void
 LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE r uuid:=da2_endpoint.authorized_run(); snapshot jsonb; cities jsonb; data bytea;
BEGIN
 IF session_user<>'taiko_bot' OR r IS NULL OR r IS DISTINCT FROM current_setting('taiko.run_id')::uuid
  OR jsonb_typeof(payload) IS DISTINCT FROM 'object' THEN RAISE EXCEPTION 'invalid map update'; END IF;
 SELECT attributes INTO STRICT snapshot FROM catalog.item WHERE run_id=r AND name='arcade_map-v1' AND ordinal=0 FOR UPDATE;
 IF city IS NULL THEN
   IF payload->>'schema_version' IS DISTINCT FROM '1' OR jsonb_typeof(payload->'taklist') IS DISTINCT FROM 'array'
      OR jsonb_array_length(payload->'taklist')=0 THEN RAISE EXCEPTION 'invalid national snapshot'; END IF;
   IF (snapshot#>>'{taklistSnapshot,fetched_at_epoch}')::bigint>(payload->>'fetched_at_epoch')::bigint THEN RETURN; END IF;
   snapshot:=jsonb_set(snapshot,'{taklistSnapshot}',payload);
 ELSE
   IF payload->>'schema_version' IS DISTINCT FROM '3' OR payload#>>'{result,city,city_code}' IS DISTINCT FROM city
    OR jsonb_typeof(payload#>'{result,shops}') IS DISTINCT FROM 'array'
    OR NOT EXISTS(SELECT FROM catalog.item i CROSS JOIN LATERAL jsonb_array_elements(i.attributes) c
     WHERE i.run_id=r AND i.name='city.json' AND c->>'city_code'=city) THEN RAISE EXCEPTION 'invalid city snapshot'; END IF;
   IF EXISTS(SELECT FROM jsonb_array_elements(snapshot->'citySnapshots') c WHERE c#>>'{result,city,city_code}'=city
       AND (c->>'cached_at_epoch')::bigint>(payload->>'cached_at_epoch')::bigint) THEN RETURN; END IF;
   SELECT coalesce(jsonb_agg(c),'[]'::jsonb) INTO cities FROM jsonb_array_elements(snapshot->'citySnapshots') c
     WHERE c#>>'{result,city,city_code}'<>city;
   snapshot:=jsonb_set(snapshot,'{citySnapshots}',cities||payload);
 END IF;
 data:=convert_to(snapshot::text,'UTF8');
 UPDATE catalog.item SET attributes=snapshot WHERE run_id=r AND name='arcade_map-v1' AND ordinal=0;
 UPDATE catalog.dataset SET original_bytes=data,digest=encode(sha256(data),'hex'),byte_size=octet_length(data)
  WHERE run_id=r AND name='arcade_map-v1';
END $$;
ALTER FUNCTION catalog.bot_arcade_cache(text,jsonb) OWNER TO da2_catalog_owner;
REVOKE ALL ON FUNCTION catalog.bot_arcade_cache(text,jsonb) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION catalog.bot_arcade_cache(text,jsonb) TO da2_catalog_app;

-- Only the native authenticated session can use encrypted Hiroba records.
-- NULL actor is reserved for the public-profile service account.
CREATE OR REPLACE FUNCTION principal.bot_hiroba(actor text,sid text)
RETURNS TABLE(ref text,blob bytea)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE r uuid:=da2_endpoint.authorized_run();
BEGIN
 IF session_user<>'taiko_bot' OR r IS NULL OR r IS DISTINCT FROM current_setting('taiko.run_id')::uuid
   OR sid IS NULL OR sid !~ '^[0-9]{10,14}$'
   OR (actor IS NULL AND sid<>'862074224984')
   OR (actor IS NOT NULL AND (actor !~ '^(onebot_v11|qq_official):.+$' OR NOT EXISTS(
       SELECT FROM principal.bind b WHERE b.run_id=r AND b.id=sid AND b.qq=actor AND b.source='hiroba')))
 THEN RAISE EXCEPTION 'invalid Hiroba access'; END IF;
 -- A verified binding may use this card from either Bot channel.
 -- configured_by_qq records who supplied the credential, not the channel of use.
 RETURN QUERY SELECT c.secret_ref,e.ciphertext FROM principal.web_hiroba_credentials c
  JOIN principal.hiroba_envelope e USING(run_id,secret_ref) WHERE c.run_id=r AND c.taiko_no=sid;
END $$;
ALTER FUNCTION principal.bot_hiroba(text,text) OWNER TO da2_principal_owner;
REVOKE ALL ON FUNCTION principal.bot_hiroba(text,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION principal.bot_hiroba(text,text) TO da2_principal_app;

CREATE OR REPLACE FUNCTION principal.store_bot_hiroba(actor text,sid text,ref text,blob bytea) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE r uuid:=da2_endpoint.authorized_run();
BEGIN
 IF session_user<>'taiko_bot' OR r IS NULL OR r IS DISTINCT FROM current_setting('taiko.run_id')::uuid
   OR sid IS NULL OR sid !~ '^[0-9]{10,14}$' OR coalesce(ref,'') !~ '^da2-hiroba-[a-f0-9]{64}$'
   OR coalesce(actor,'') !~ '^(onebot_v11|qq_official):.+$'
   OR NOT EXISTS(SELECT FROM principal.bind b WHERE b.run_id=r AND b.id=sid AND b.qq=actor AND b.source='hiroba')
 THEN RAISE EXCEPTION 'invalid Hiroba binding'; END IF;
 INSERT INTO principal.hiroba_envelope(run_id,partition_key,secret_ref,ciphertext) VALUES(r,'runtime',ref,blob);
 INSERT INTO principal.web_hiroba_credentials(run_id,taiko_no,configured_by_qq,secret_ref)
 VALUES(r,sid,actor,ref) ON CONFLICT(run_id,taiko_no) DO UPDATE
 SET configured_by_qq=excluded.configured_by_qq,secret_ref=excluded.secret_ref;
END $$;
ALTER FUNCTION principal.store_bot_hiroba(text,text,text,bytea) OWNER TO da2_principal_owner;
REVOKE ALL ON FUNCTION principal.store_bot_hiroba(text,text,text,bytea) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION principal.store_bot_hiroba(text,text,text,bytea) TO da2_principal_app;

GRANT USAGE ON SCHEMA principal TO da2_score_owner;
GRANT SELECT ON principal.bindings,principal.binding_states TO da2_score_owner;
GRANT SELECT,INSERT ON score.native_origin TO da2_score_owner;
DROP POLICY IF EXISTS bot_hiroba_origin ON score.native_origin;
CREATE POLICY bot_hiroba_origin ON score.native_origin TO da2_score_owner
 USING(session_user='taiko_bot' AND run_id=da2_endpoint.authorized_run());
CREATE OR REPLACE FUNCTION score.admit_hiroba(actor text,sid text,selected boolean) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE r uuid:=da2_endpoint.authorized_run(); k text:='score/'||encode(sha256(convert_to(sid,'UTF8')),'hex');
 typ text; baseline text;
BEGIN
 IF session_user<>'taiko_bot' OR r IS NULL OR r IS DISTINCT FROM current_setting('taiko.run_id')::uuid
    OR coalesce(actor,'') !~ '^(onebot_v11|qq_official):.+$' OR sid IS NULL OR sid !~ '^[0-9]{10,14}$'
    OR selected IS NULL THEN RAISE EXCEPTION 'invalid native scope'; END IF;
 PERFORM pg_advisory_xact_lock(hashtextextended('score/'||r||'/'||sid,0));
 PERFORM pg_advisory_xact_lock(hashtextextended('principal/'||r||'/'||actor,0));
 IF NOT EXISTS(SELECT FROM principal.bindings WHERE run_id=r AND qq=actor AND id=sid
             AND (NOT selected OR is_current=1) AND source='hiroba')
 OR (selected AND EXISTS(SELECT FROM principal.binding_states WHERE run_id=r AND identity_key=actor AND current_virtual<>0))
 OR EXISTS(SELECT FROM score.taiko_source_lifecycle WHERE run_id=r AND taiko_id=sid)
 THEN RAISE EXCEPTION 'native source not active'; END IF;
 SELECT kind INTO typ FROM score.source WHERE run_id=r AND partition_key=k AND source_id=sid;
 IF typ='managed' THEN RETURN typ; END IF;
 IF typ='current_only' THEN
    SELECT c.digest INTO baseline FROM score.current_seal c JOIN score.observation o
       USING(run_id,partition_key,source_id,revision,digest)
       JOIN score.raw_record b USING(run_id,partition_key,source_id,digest)
       WHERE c.run_id=r AND c.partition_key=k AND c.source_id=sid AND o.ordinal=0
       AND o.logical_name='current' AND o.writer_source='hiroba'
       AND coalesce(o.source_account,sid)=sid
       AND convert_from(b.original_bytes,'UTF8')::jsonb #>> '{profile,userid}'=sid;
    IF baseline IS NULL THEN RAISE EXCEPTION 'unverified baseline'; END IF;
 ELSIF typ IS NOT NULL OR EXISTS(SELECT FROM score.source WHERE source_id=sid)
 OR EXISTS(SELECT FROM score.deleted_bundle WHERE source_id=sid) THEN
    RAISE EXCEPTION 'excluded source';
 END IF;
 INSERT INTO score.native_origin(run_id,partition_key,source_id,baseline_digest) VALUES(r,k,sid,baseline);
 IF typ='current_only' THEN
    UPDATE score.source SET kind='managed' WHERE run_id=r AND partition_key=k AND source_id=sid;
 END IF;
 RETURN coalesce(typ,'new');
END $$;
ALTER FUNCTION score.admit_hiroba(text,text,boolean) OWNER TO da2_score_owner;
REVOKE ALL ON FUNCTION score.admit_hiroba(text,text,boolean) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION score.admit_hiroba(text,text,boolean) TO da2_score_app;
COMMIT;
