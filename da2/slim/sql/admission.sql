-- Replace admission functions so writers create and validate da2_slim sources.
-- Binding, ownership and lifecycle checks stay in their existing domains.
BEGIN;

CREATE OR REPLACE FUNCTION da2_slim.admit_source(sid text, p_kind text, p_region text)
 RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE s da2_slim.score_source%ROWTYPE;
BEGIN
 IF sid IS NULL OR length(sid)=0 OR p_kind NOT IN ('real','manual','merged')
    OR p_region NOT IN ('cn','overseas','unknown') THEN
   RAISE EXCEPTION 'invalid source';
 END IF;
 SELECT * INTO s FROM da2_slim.score_source WHERE id=sid FOR UPDATE;
 IF FOUND THEN
   IF coalesce((s.extra->>'deleted')::boolean,false)
      OR coalesce((s.extra->>'excluded')::boolean,false) THEN
     RAISE EXCEPTION 'excluded source';
   END IF;
   UPDATE da2_slim.score_source
      SET kind=CASE WHEN s.kind='manual' THEN s.kind ELSE p_kind END,
          region=CASE WHEN s.region='unknown' THEN p_region ELSE s.region END
    WHERE id=sid;
   RETURN s.kind;
 END IF;
 INSERT INTO da2_slim.score_source(id,kind,region,last_snapshot_key,extra)
 VALUES(sid,p_kind,p_region,NULL,'{"current_present":false}'::jsonb);
 RETURN 'new';
END
$$;
ALTER FUNCTION da2_slim.admit_source(text,text,text) OWNER TO da2_score_owner;
REVOKE ALL ON FUNCTION da2_slim.admit_source(text,text,text) FROM PUBLIC;

CREATE OR REPLACE FUNCTION da2_slim.readmit_source(sid text) RETURNS void
 LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
 UPDATE da2_slim.score_source
    SET extra = extra - 'excluded' - 'exclusion_reason'
  WHERE id=sid
    AND coalesce((extra->>'excluded')::boolean,false)
    AND NOT coalesce((extra->>'deleted')::boolean,false);
END $$;
ALTER FUNCTION da2_slim.readmit_source(text) OWNER TO da2_score_owner;
REVOKE ALL ON FUNCTION da2_slim.readmit_source(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION da2_slim.readmit_source(text) TO taiko_db_admin;

CREATE OR REPLACE FUNCTION score.admit_wahlap(actor text, sid text)
 RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE r uuid:=da2_endpoint.authorized_run();
BEGIN
 IF session_user <> 'taiko_bot' OR r IS NULL OR r IS DISTINCT FROM current_setting('taiko.run_id')::uuid
    OR actor IS NULL OR actor !~ '^(onebot_v11|qq_official):' OR sid IS NULL OR sid !~ '^[0-9]{1,25}$'
    OR sid ~ '^98[0-9]{16}$' THEN RAISE EXCEPTION 'invalid native scope'; END IF;
 PERFORM pg_advisory_xact_lock(hashtextextended('score/'||r||'/'||sid,0));
 PERFORM pg_advisory_xact_lock(hashtextextended('principal/'||r||'/'||actor,0));
 IF NOT EXISTS(SELECT FROM principal.bind WHERE run_id=r AND qq=actor AND id=sid
             AND is_current=1 AND source='wahlap')
 OR EXISTS(SELECT FROM principal.taiko_bind_identity_state WHERE run_id=r AND identity_key=actor AND current_virtual<>0)
 OR EXISTS(SELECT FROM score.taiko_source_lifecycle WHERE run_id=r AND taiko_id=sid)
 THEN RAISE EXCEPTION 'native source not active'; END IF;
 PERFORM da2_slim.readmit_source(sid);
 RETURN da2_slim.admit_source(sid,'real','cn');
END
$$;
REVOKE ALL ON FUNCTION score.admit_wahlap(text,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION score.admit_wahlap(text,text) TO da2_score_app;

CREATE OR REPLACE FUNCTION score.admit_hiroba(actor text, sid text, selected boolean)
 RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE r uuid:=da2_endpoint.authorized_run();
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
 PERFORM da2_slim.readmit_source(sid);
 RETURN da2_slim.admit_source(sid,'real','overseas');
END
$$;
ALTER FUNCTION score.admit_hiroba(text,text,boolean) OWNER TO da2_score_owner;
REVOKE ALL ON FUNCTION score.admit_hiroba(text,text,boolean) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION score.admit_hiroba(text,text,boolean) TO da2_score_app;

CREATE OR REPLACE FUNCTION score.admit_public(fingerprint text, sid text)
 RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE r uuid:=da2_endpoint.authorized_run();
BEGIN
 IF session_user <> 'taiko_bot' OR r IS NULL OR r IS DISTINCT FROM current_setting('taiko.run_id')::uuid
    OR coalesce(fingerprint,'') !~ '^[0-9a-f]{64}$' OR sid IS NULL OR sid !~ '^[0-9]{1,25}$'
    OR sid ~ '^98[0-9]{16}$' THEN RAISE EXCEPTION 'invalid native scope'; END IF;
 PERFORM pg_advisory_xact_lock(hashtextextended('score/'||r||'/'||sid,0));
 PERFORM 1 FROM score.public_score_tokens WHERE run_id=r AND token_hash=fingerprint AND taiko_id=sid FOR UPDATE;
 IF NOT FOUND OR EXISTS(SELECT FROM score.taiko_source_lifecycle WHERE run_id=r AND taiko_id=sid)
 THEN RAISE EXCEPTION 'native source not active'; END IF;
 RETURN da2_slim.admit_source(sid,'real','unknown');
END
$$;
ALTER FUNCTION score.admit_public(text,text) OWNER TO da2_score_owner;
REVOKE ALL ON FUNCTION score.admit_public(text,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION score.admit_public(text,text) TO da2_score_app;

CREATE OR REPLACE FUNCTION score.admit_proxy(a jsonb, provider text, s text)
 RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE r uuid:=da2_endpoint.authorized_run();
 sc text:=CASE provider WHEN 'wahlap' THEN 'wahlap_update' WHEN 'hiroba' THEN 'hiroba_sync' END;
BEGIN
 IF sc IS NULL OR s IS NULL OR s ~ '^98[0-9]{16}$' OR identity.bot_proxy_authorize(a,sc,NULL,s,provider) IS NULL
 OR EXISTS(SELECT FROM score.taiko_source_lifecycle WHERE run_id=r AND taiko_id=s)
 THEN RAISE EXCEPTION 'inactive grant'; END IF;
 PERFORM pg_advisory_xact_lock(hashtextextended('score/'||r||'/'||s,0));
 PERFORM da2_slim.readmit_source(s);
 RETURN da2_slim.admit_source(s,'real',CASE provider WHEN 'wahlap' THEN 'cn' ELSE 'overseas' END);
END
$$;
ALTER FUNCTION score.admit_proxy(jsonb,text,text) OWNER TO da2_score_owner;
REVOKE ALL ON FUNCTION score.admit_proxy(jsonb,text,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION score.admit_proxy(jsonb,text,text) TO da2_score_app;

CREATE OR REPLACE FUNCTION score.admit_merged(owner_key text, sid text, members text[], profile text)
 RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE r uuid:=da2_endpoint.authorized_run();
 expected text:='u0_'||replace(owner_key,':','_');
BEGIN
 IF length(expected)>128 THEN expected:='u0_'||encode(sha256(convert_to(owner_key,'UTF8')),'hex'); END IF;
 IF session_user<>'taiko_bot' OR r IS NULL OR r IS DISTINCT FROM current_setting('taiko.run_id')::uuid
    OR coalesce(owner_key,'') !~ '^(onebot_v11|qq_official):[A-Za-z0-9_-]{1,128}$'
    OR sid IS DISTINCT FROM expected OR coalesce(cardinality(members),0) NOT BETWEEN 2 AND 128
    OR (SELECT count(DISTINCT m) FROM unnest(members) m WHERE m ~ '^[0-9]{1,25}$')<>cardinality(members)
 THEN RAISE EXCEPTION 'invalid merged source'; END IF;
 PERFORM pg_advisory_xact_lock(hashtextextended('score/'||r||'/'||sid,0));
 PERFORM pg_advisory_xact_lock(hashtextextended('principal/'||r||'/'||owner_key,0));
 IF NOT EXISTS(SELECT FROM principal.binding_states WHERE run_id=r AND identity_key=owner_key AND current_virtual=1)
 OR NOT EXISTS(SELECT FROM principal.bindings WHERE run_id=r AND qq=owner_key AND is_current=1 AND id=profile)
 OR (SELECT array_agg(id::text ORDER BY slot_index) FROM principal.bindings WHERE run_id=r AND qq=owner_key)
        IS DISTINCT FROM members
 OR EXISTS(SELECT FROM score.taiko_source_lifecycle WHERE run_id=r AND taiko_id=sid)
 THEN RAISE EXCEPTION 'binding changed'; END IF;
 RETURN da2_slim.admit_source(sid,'merged','unknown');
END
$$;
ALTER FUNCTION score.admit_merged(text,text,text[],text) OWNER TO da2_score_owner;
REVOKE ALL ON FUNCTION score.admit_merged(text,text,text[],text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION score.admit_merged(text,text,text[],text) TO da2_score_app;

CREATE OR REPLACE FUNCTION score.manual_command(op text, actor jsonb, sid text, args jsonb)
 RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE r uuid:=da2_endpoint.authorized_run(); result jsonb; existing da2_slim.score_source%ROWTYPE;
BEGIN
 IF session_user<>'taiko_sync' OR r IS NULL OR r IS DISTINCT FROM current_setting('taiko.run_id')::uuid
   THEN RAISE EXCEPTION 'invalid scope'; END IF;
 result:=identity.manual_command(op,actor,sid,args);
 IF op NOT IN ('create','edit','rename') OR result?'replay' THEN RETURN result; END IF;
 IF sid IS DISTINCT FROM result->>'taikoId' OR EXISTS(SELECT FROM score.taiko_source_lifecycle
  WHERE run_id=r AND taiko_id=sid AND status<>'restored') THEN RAISE EXCEPTION 'inactive source'; END IF;
 SELECT * INTO existing FROM da2_slim.score_source WHERE id=sid FOR UPDATE;
 IF op='create' THEN
  IF existing.id IS NOT NULL
   THEN RAISE EXCEPTION 'occupied' USING ERRCODE='P0409'; END IF;
  INSERT INTO da2_slim.score_source(id,kind,region,last_snapshot_key,extra)
  VALUES(sid,'manual','unknown',NULL,'{"current_present":false}'::jsonb);
  RETURN result||jsonb_build_object('origin','new');
 END IF;
 IF existing.id IS NULL OR coalesce((existing.extra->>'deleted')::boolean,false)
    OR coalesce((existing.extra->>'excluded')::boolean,false)
    OR existing.kind<>'manual' THEN
   RAISE EXCEPTION 'manual account without score';
 END IF;
 RETURN result||jsonb_build_object('origin','managed');
END
$$;
ALTER FUNCTION score.manual_command(text,jsonb,text,jsonb) OWNER TO da2_score_owner;
REVOKE ALL ON FUNCTION score.manual_command(text,jsonb,text,jsonb) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION score.manual_command(text,jsonb,text,jsonb) TO da2_score_app;

CREATE OR REPLACE FUNCTION score.viewer_lease(u numeric, b numeric, s text, provider text,
    credential text, admit boolean)
 RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE r uuid:=da2_endpoint.authorized_run();
BEGIN
 IF session_user<>'taiko_sync' OR r IS NULL OR admit IS NULL
 OR identity.viewer_lease(r,u,b,s,provider,credential) IS NOT TRUE
 OR EXISTS(SELECT FROM score.taiko_source_lifecycle WHERE run_id=r AND taiko_id=s)
 THEN RAISE EXCEPTION 'inactive binding'; END IF;
 IF NOT admit THEN RETURN 'verified'; END IF;
 PERFORM da2_slim.readmit_source(s);
 RETURN da2_slim.admit_source(s,'real',
   CASE provider WHEN 'wahlap' THEN 'cn' WHEN 'hiroba' THEN 'overseas' ELSE 'unknown' END);
END
$$;
ALTER FUNCTION score.viewer_lease(numeric,numeric,text,text,text,boolean) OWNER TO da2_score_owner;
REVOKE ALL ON FUNCTION score.viewer_lease(numeric,numeric,text,text,text,boolean) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION score.viewer_lease(numeric,numeric,text,text,text,boolean) TO da2_score_app;
COMMIT;
