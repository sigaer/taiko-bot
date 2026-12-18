-- Manual accounts and score publications share the EX lease and one PG transaction.
BEGIN;
CREATE SEQUENCE IF NOT EXISTS identity.manual_code_seq;
ALTER SEQUENCE identity.manual_code_seq OWNER TO da2_identity_owner;
SELECT setval('identity.manual_code_seq',greatest((SELECT last_value FROM identity.manual_code_seq),
 (SELECT coalesce(max(id),0)+1 FROM identity.taiko_manual_claim_codes))::bigint,false);
CREATE TABLE IF NOT EXISTS identity.manual_operation (
 run_id uuid NOT NULL, operation_id text NOT NULL, taiko_id text NOT NULL, kind text NOT NULL,
 actor_kind text NOT NULL, actor_key text NOT NULL, nickname text NOT NULL, backup_key text, backup jsonb,
 created_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY(run_id,operation_id), UNIQUE(run_id,kind,taiko_id));
ALTER TABLE identity.manual_operation OWNER TO da2_identity_owner;
REVOKE ALL ON identity.manual_operation FROM PUBLIC;
GRANT USAGE ON SCHEMA principal, product, score TO da2_identity_owner;
GRANT SELECT,DELETE ON product.web_player_goals,score.web_song_locks TO da2_identity_owner;
GRANT SELECT,INSERT,DELETE,UPDATE(visible,is_current,slot_index) ON principal.bind TO da2_identity_owner;
GRANT USAGE ON SEQUENCE principal.bind_row_id_seq TO da2_identity_owner;
DROP POLICY IF EXISTS manual_goals ON product.web_player_goals;
CREATE POLICY manual_goals ON product.web_player_goals TO da2_identity_owner
 USING(session_user='taiko_sync' AND run_id=da2_endpoint.authorized_run());
DROP POLICY IF EXISTS manual_locks ON score.web_song_locks;
CREATE POLICY manual_locks ON score.web_song_locks TO da2_identity_owner
 USING(session_user='taiko_sync' AND run_id=da2_endpoint.authorized_run());

-- Called only from the authenticated Viewer socket. Bot credentials are checked
-- before entering this function. Recheck Viewer sessions under the user lock.
CREATE OR REPLACE FUNCTION identity.manual_command(op text, actor jsonb, sid text, args jsonb)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE
 r uuid:=da2_endpoint.authorized_run(); who text:=actor->>'kind'; k text; u numeric; h text;
 proof text:=args->>'hash'; nick text:=args->>'nickname'; nonce text:=args->>'operationId';
 stamp timestamp:=clock_timestamp() AT TIME ZONE 'Asia/Shanghai'; prev record; a record;
 b numeric; v numeric; q text; nxt bigint; idx int; rowid bigint; result jsonb; backup jsonb;
BEGIN
 IF session_user<>'taiko_sync' OR r IS NULL OR r IS DISTINCT FROM current_setting('taiko.run_id')::uuid
 THEN RAISE EXCEPTION 'invalid caller'; END IF;
 IF who='viewer' AND (actor->>'userId') ~ '^[1-9][0-9]*$' AND (actor->>'credential') ~ '^[a-f0-9]{64}$' THEN
  k:=actor->>'userId'; u:=k::numeric;
  h:=encode(sha256(convert_to(actor->>'credential','UTF8')),'hex');
  PERFORM FROM identity.web_user_accounts WHERE run_id=r AND id=u FOR UPDATE;
  PERFORM pg_advisory_xact_lock(hashtextextended(h,0));
  IF NOT EXISTS(SELECT FROM identity.live_session WHERE run_id=r AND user_id=u AND session_hash=h)
  THEN RAISE EXCEPTION 'invalid session' USING ERRCODE='P0403'; END IF;
 ELSIF who='bot' AND (actor->>'identityKey') ~ '^[^:]+:.+$' AND length(actor->>'identityKey')<=191 THEN
  k:=actor->>'identityKey';
  PERFORM pg_advisory_xact_lock(hashtextextended('manual/'||r||'/'||k,0));
  PERFORM FROM principal.bind WHERE run_id=r AND qq=k ORDER BY slot_index FOR UPDATE;
 ELSE RAISE EXCEPTION 'invalid actor' USING ERRCODE='P0403'; END IF;
 IF op='create' THEN
  IF nonce IS NULL OR nonce !~ '^[a-f0-9]{32}$' OR coalesce(length(trim(nick)),0) NOT BETWEEN 1 AND 24
   THEN RAISE EXCEPTION 'invalid input' USING ERRCODE='P0400'; END IF;
  PERFORM pg_advisory_xact_lock(hashtextextended('creation/'||r||'/'||nonce,0));
  SELECT actor_kind,actor_key,nickname,taiko_id INTO prev FROM identity.manual_operation
   WHERE run_id=r AND operation_id=nonce AND kind='create'
   UNION ALL SELECT actor_kind,actor_key,nickname,taiko_id FROM identity.taiko_manual_creations
    WHERE run_id=r AND operation_id=nonce AND status='ready';
  IF FOUND THEN
    IF prev.actor_kind<>who OR prev.actor_key<>k THEN RAISE EXCEPTION 'invalid owner' USING ERRCODE='P0403'; END IF;
    IF prev.nickname<>nick THEN RAISE EXCEPTION 'changed request' USING ERRCODE='P0409'; END IF;
    RETURN jsonb_build_object('taikoId',prev.taiko_id,'replay',true);
  END IF;
 ELSIF op='claim' THEN
  SELECT taiko_id INTO sid FROM identity.taiko_manual_claim_codes
    WHERE run_id=r AND code_hash=proof AND consumed_at IS NULL AND expires_at>stamp FOR UPDATE;
  IF NOT FOUND THEN
   SELECT taiko_id INTO sid FROM identity.taiko_manual_grant_receipts WHERE run_id=r
    AND kind='claim' AND actor_kind=who AND actor_key=k AND proof_key=proof ORDER BY created_at DESC LIMIT 1;
   IF NOT FOUND THEN RAISE EXCEPTION 'expired' USING ERRCODE='P0401'; END IF;
   op:='replay';
  END IF;
 ELSIF coalesce(sid,'')='' THEN
  IF who='viewer' THEN
   SELECT taiko_id INTO sid FROM identity.web_taiko_bindings WHERE run_id=r AND user_id=u AND source='manual'
    ORDER BY is_current DESC,id LIMIT 1;
  ELSE
   SELECT id INTO sid FROM principal.bind WHERE run_id=r AND qq=k AND source='manual'
    ORDER BY is_current DESC,slot_index,row_id LIMIT 1;
  END IF;
  IF NOT FOUND THEN RAISE EXCEPTION 'no account' USING ERRCODE='P0404'; END IF;
 END IF;
 IF sid IS NULL OR sid !~ '^98[0-9]{16}$' THEN RAISE EXCEPTION 'invalid id' USING ERRCODE='P0400'; END IF;
 PERFORM pg_advisory_xact_lock(hashtextextended('manual-source/'||r||'/'||sid,0));
 IF who='bot' AND op='delete' THEN
  PERFORM 1 FROM identity.web_user_accounts owner JOIN identity.web_taiko_bindings link
   ON link.run_id=owner.run_id AND link.user_id=owner.id
   WHERE link.run_id=r AND link.taiko_id=sid AND link.source='manual' FOR UPDATE OF owner;
 END IF;
 SELECT id,user_id INTO b,v FROM identity.web_taiko_bindings WHERE run_id=r AND taiko_id=sid
   AND source='manual' AND manual_account_id=sid FOR UPDATE;
 SELECT qq INTO q FROM principal.bind WHERE run_id=r AND id=sid AND source='manual' ORDER BY row_id LIMIT 1 FOR UPDATE;
 IF op='create' THEN
  IF b IS NOT NULL OR q IS NOT NULL OR EXISTS(SELECT FROM identity.taiko_manual_creations WHERE run_id=r AND taiko_id=sid)
    THEN RAISE EXCEPTION 'occupied' USING ERRCODE='P0409'; END IF;
  INSERT INTO identity.manual_operation(run_id,operation_id,taiko_id,kind,actor_kind,actor_key,nickname)
    VALUES(r,nonce,sid,op,who,k,nick);
  INSERT INTO identity.taiko_manual_accounts(run_id,partition_key,taiko_id,nickname,created_by,created_at,updated_at)
    VALUES(r,'runtime',sid,nick,who,stamp,stamp);
 ELSIF op<>'claim' AND ((who='viewer' AND u IS DISTINCT FROM v) OR (who='bot' AND k IS DISTINCT FROM q)) THEN
  IF op='detach' AND EXISTS(SELECT FROM identity.taiko_manual_grant_receipts WHERE run_id=r AND taiko_id=sid
    AND kind='detach' AND actor_kind=who AND actor_key=k) THEN RETURN '{"ok":true}'; END IF;
  IF op IN ('delete','lookup-delete') THEN
   SELECT backup_key,operation_id INTO prev FROM identity.manual_operation WHERE run_id=r AND taiko_id=sid
    AND kind='delete' AND actor_kind=who AND actor_key=k;
   IF FOUND THEN RETURN jsonb_build_object('ok',true,'replay',true,'backup',prev.backup_key,'operationId',prev.operation_id); END IF;
  END IF;
  RAISE EXCEPTION 'invalid owner' USING ERRCODE='P0403';
 END IF;
 SELECT * INTO a FROM identity.taiko_manual_accounts WHERE run_id=r AND taiko_id=sid FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'missing account' USING ERRCODE='P0404'; END IF;
 result:=jsonb_build_object('ok',true,'taikoId',sid,'nickname',a.nickname);
 IF op IN ('resolve','lookup-delete','replay','edit') THEN RETURN result;
 ELSIF op IN ('create','claim') THEN
  IF who='viewer' THEN
   IF v IS NOT NULL AND v<>u THEN RAISE EXCEPTION 'held' USING ERRCODE='P0410'; END IF;
   IF b IS NULL AND (SELECT count(*) FROM identity.web_taiko_bindings WHERE run_id=r AND user_id=u)>=128
     THEN RAISE EXCEPTION 'too many bindings' USING ERRCODE='P0413'; END IF;
   UPDATE identity.web_taiko_bindings SET is_current=0,updated_at=stamp WHERE run_id=r AND user_id=u AND is_current=1;
   IF b IS NULL THEN
    INSERT INTO identity.web_taiko_bindings(run_id,partition_key,id,user_id,taiko_id,source,manual_account_id,
        is_current,verified_title,mydon_showcase_layout,created_at,updated_at)
     VALUES(r,'runtime',nextval('identity.taiko_binding_id_seq'),u,sid,'manual',sid,1,'手动录入','nickname',stamp,stamp);
   ELSE UPDATE identity.web_taiko_bindings SET is_current=1,updated_at=stamp WHERE run_id=r AND id=b; END IF;
  ELSE
   IF (q IS NOT NULL AND q<>k) OR (a.bot_identity_key IS NOT NULL AND a.bot_identity_key<>k)
     THEN RAISE EXCEPTION 'held' USING ERRCODE='P0411'; END IF;
   SELECT coalesce(max(slot_index),0)+1 INTO nxt FROM principal.bind WHERE run_id=r AND qq=k;
   UPDATE principal.bind SET is_current=0 WHERE run_id=r AND qq=k AND is_current<>0;
   INSERT INTO principal.bind(row_id,qq,id,visible,slot_index,is_current,source,created_at,run_id)
    VALUES(nextval('principal.bind_row_id_seq'),k,sid,0,nxt,1,'manual',stamp,r)
    ON CONFLICT(run_id,qq,id) DO UPDATE SET is_current=1 WHERE bind.source='manual';
   IF NOT FOUND THEN RAISE EXCEPTION 'occupied' USING ERRCODE='P0409'; END IF;
   UPDATE identity.taiko_manual_accounts SET bot_identity_key=k,updated_at=stamp WHERE run_id=r AND taiko_id=sid;
  END IF;
  IF op='create' THEN RETURN result; END IF;
  UPDATE identity.taiko_manual_claim_codes SET consumed_at=stamp WHERE run_id=r AND code_hash=proof AND taiko_id=sid;
 ELSIF op='issue' AND proof ~ '^[a-f0-9]{64}$' THEN
  DELETE FROM identity.taiko_manual_claim_codes WHERE run_id=r AND taiko_id=sid AND consumed_at IS NULL;
  INSERT INTO identity.taiko_manual_claim_codes(run_id,partition_key,id,taiko_id,code_hash,issued_by,expires_at,created_at)
   VALUES(r,'runtime',nextval('identity.manual_code_seq'),sid,proof,who,(args->>'expiresAt')::timestamptz AT TIME ZONE 'Asia/Shanghai',stamp);
  proof:=NULL;
 ELSIF op='rename' AND length(trim(nick)) BETWEEN 1 AND 24 THEN
  UPDATE identity.taiko_manual_accounts SET nickname=nick,updated_at=stamp WHERE run_id=r AND taiko_id=sid;
  RETURN result;
 ELSIF op='visibility' AND who='bot' AND args->>'visible' IN ('0','1') THEN
  UPDATE principal.bind SET visible=(args->>'visible')::integer WHERE run_id=r AND qq=k AND id=sid AND source='manual';
  RETURN result;
 ELSIF op IN ('detach','delete') THEN
  IF op='detach' AND (q IS NULL OR b IS NULL) THEN RAISE EXCEPTION 'last owner' USING ERRCODE='P0412'; END IF;
  IF op='delete' THEN
   IF (args->>'confirmed') IS DISTINCT FROM 'true' OR args->>'commitId' IS NULL THEN RAISE EXCEPTION 'confirmation required'; END IF;
   backup:=jsonb_build_object('account',to_jsonb(a),'commitId',args->>'commitId',
    'bindings',(SELECT jsonb_agg(t) FROM identity.web_taiko_bindings t WHERE run_id=r AND id=b),
    'bot',(SELECT jsonb_agg(t) FROM principal.bind t WHERE run_id=r AND id=sid AND source='manual'),
    'titles',(SELECT jsonb_agg(t) FROM identity.web_taiko_binding_mydon_showcase_titles t WHERE run_id=r AND binding_id=b),
    'locks',(SELECT jsonb_agg(t) FROM score.web_song_locks t WHERE run_id=r AND taiko_id=sid),
    'goals',(SELECT jsonb_agg(t) FROM product.web_player_goals t WHERE run_id=r AND binding_id=b),
    'claims',(SELECT jsonb_agg(t) FROM identity.taiko_manual_claim_codes t WHERE run_id=r AND taiko_id=sid));
   INSERT INTO identity.manual_operation(run_id,operation_id,taiko_id,kind,actor_kind,actor_key,nickname,backup_key,backup)
     VALUES(r,nonce,sid,op,who,k,a.nickname,args->>'backup',backup);
  END IF;
  IF b IS NOT NULL AND (op='delete' OR who='viewer') THEN
   DELETE FROM product.web_player_goals WHERE run_id=r AND binding_id=b AND user_id=v;
   DELETE FROM identity.web_taiko_binding_mydon_showcase_titles WHERE run_id=r AND binding_id=b;
   DELETE FROM identity.web_taiko_bindings WHERE run_id=r AND user_id=v AND id=b AND source='manual'
     RETURNING is_current INTO idx;
   IF idx=1 THEN
     UPDATE identity.web_taiko_bindings SET is_current=1,updated_at=stamp
      WHERE run_id=r AND user_id=v AND id=(SELECT min(id) FROM identity.web_taiko_bindings WHERE run_id=r AND user_id=v);
   END IF;
  END IF;
  IF q IS NOT NULL AND (op='delete' OR who='bot') THEN
   DELETE FROM principal.bind WHERE run_id=r AND id=sid AND qq=q AND source='manual';
   idx:=0;
   FOR rowid IN SELECT row_id FROM principal.bind WHERE run_id=r AND qq=q ORDER BY slot_index,row_id FOR UPDATE LOOP
    idx:=idx+1;
    UPDATE principal.bind SET slot_index=idx WHERE run_id=r AND row_id=rowid;
   END LOOP;
   IF NOT EXISTS(SELECT FROM principal.bind WHERE run_id=r AND qq=q AND is_current=1) THEN
    UPDATE principal.bind SET is_current=1 WHERE run_id=r AND qq=q AND slot_index=1;
   END IF;
   UPDATE identity.taiko_manual_accounts SET bot_identity_key=NULL,updated_at=stamp WHERE run_id=r AND taiko_id=sid;
  END IF;
  IF op='delete' THEN
   DELETE FROM score.web_song_locks WHERE run_id=r AND taiko_id=sid;
   DELETE FROM identity.taiko_manual_claim_codes WHERE run_id=r AND taiko_id=sid;
   DELETE FROM identity.taiko_manual_accounts WHERE run_id=r AND taiko_id=sid;
   RETURN jsonb_build_object('ok',true,'backup',args->>'backup','operationId',nonce);
  END IF;
 ELSE RAISE EXCEPTION 'invalid command' USING ERRCODE='P0400';
 END IF;
 INSERT INTO identity.taiko_manual_grant_receipts(run_id,partition_key,operation_id,taiko_id,kind,actor_kind,actor_key,proof_key,created_at)
  VALUES(r,'runtime',nonce,sid,op,who,k,proof,stamp);
 RETURN result;
END $$;
ALTER FUNCTION identity.manual_command(text,jsonb,text,jsonb) OWNER TO da2_identity_owner;
REVOKE ALL ON FUNCTION identity.manual_command(text,jsonb,text,jsonb) FROM PUBLIC;
GRANT USAGE ON SCHEMA identity TO da2_score_owner;
GRANT EXECUTE ON FUNCTION identity.manual_command(text,jsonb,text,jsonb) TO da2_score_owner;

CREATE OR REPLACE FUNCTION score.manual_command(op text, actor jsonb, sid text, args jsonb)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE r uuid:=da2_endpoint.authorized_run(); k text:= 'score/'||encode(sha256(convert_to(sid,'UTF8')),'hex');
 typ text; baseline text; result jsonb;
BEGIN
 IF session_user<>'taiko_sync' OR r IS NULL OR r IS DISTINCT FROM current_setting('taiko.run_id')::uuid
   THEN RAISE EXCEPTION 'invalid scope'; END IF;
 result:=identity.manual_command(op,actor,sid,args);
 IF op NOT IN ('create','edit','rename') OR result?'replay' THEN RETURN result; END IF;
 IF sid IS DISTINCT FROM result->>'taikoId' OR EXISTS(SELECT FROM score.taiko_source_lifecycle
  WHERE run_id=r AND taiko_id=sid AND status<>'restored') THEN RAISE EXCEPTION 'inactive source'; END IF;
 SELECT kind INTO typ FROM score.source WHERE run_id=r AND partition_key=k AND source_id=sid;
 IF op='create' THEN
  IF typ IS NOT NULL OR EXISTS(SELECT FROM score.deleted_bundle WHERE source_id=sid)
   THEN RAISE EXCEPTION 'occupied' USING ERRCODE='P0409'; END IF;
 ELSIF typ='current_only' THEN
  SELECT c.digest INTO baseline FROM score.current_seal c JOIN score.observation o
   USING(run_id,partition_key,source_id,revision,digest) JOIN score.raw_record a USING(run_id,partition_key,source_id,digest)
   WHERE c.run_id=r AND c.partition_key=k AND c.source_id=sid AND o.ordinal=0 AND o.logical_name='current'
    AND coalesce(o.source_account,sid)=sid AND convert_from(a.original_bytes,'UTF8')::jsonb #>> '{profile,userid}'=sid;
  IF baseline IS NULL THEN RAISE EXCEPTION 'bad manual baseline'; END IF;
 ELSIF typ IS DISTINCT FROM 'managed' THEN RAISE EXCEPTION 'manual account without score'; END IF;
 IF typ IS DISTINCT FROM 'managed' THEN
  INSERT INTO score.native_origin(run_id,partition_key,source_id,baseline_digest) VALUES(r,k,sid,baseline);
  IF typ='current_only' THEN UPDATE score.source SET kind='managed' WHERE run_id=r AND partition_key=k AND source_id=sid; END IF;
 END IF;
 RETURN result||jsonb_build_object('origin',coalesce(typ,'new'));
END $$;
ALTER FUNCTION score.manual_command(text,jsonb,text,jsonb) OWNER TO da2_score_owner;
REVOKE ALL ON FUNCTION score.manual_command(text,jsonb,text,jsonb) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION score.manual_command(text,jsonb,text,jsonb) TO da2_score_app;
COMMIT;
