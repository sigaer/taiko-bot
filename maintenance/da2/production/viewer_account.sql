-- Keep web sessions, token hashes and source objects in their respective domains.
BEGIN;
CREATE SEQUENCE IF NOT EXISTS identity.account_id_seq;
ALTER SEQUENCE identity.account_id_seq OWNER TO da2_identity_owner;
SELECT setval('identity.account_id_seq',greatest((SELECT last_value FROM identity.account_id_seq),
 (SELECT coalesce(max(id),0)+1 FROM identity.web_user_accounts))::bigint,false);
GRANT USAGE ON SEQUENCE identity.account_id_seq TO da2_identity_app;
GRANT UPDATE(is_current,updated_at) ON identity.web_taiko_bindings TO da2_identity_app;
DROP POLICY IF EXISTS viewer_binding_switch ON identity.web_taiko_bindings;
CREATE POLICY viewer_binding_switch ON identity.web_taiko_bindings FOR UPDATE TO da2_identity_app
 USING (session_user='taiko_viewer' AND run_id=da2_endpoint.authorized_run())
 WITH CHECK (session_user='taiko_viewer' AND run_id=da2_endpoint.authorized_run() AND is_current IN(0,1));

-- The private write worker checks the authenticated Viewer session again under
-- the source lock. Binding changes and session revocation wait for this commit.
CREATE OR REPLACE FUNCTION identity.viewer_lease(r uuid,u numeric,b numeric,s text,provider text,credential text)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
 IF session_user<>'taiko_sync' OR r IS DISTINCT FROM da2_endpoint.authorized_run()
 OR r IS DISTINCT FROM current_setting('taiko.run_id')::uuid OR credential IS NULL
 OR credential !~ '^[0-9a-f]{64}$' OR s IS NULL OR s !~ '^[0-9]{1,25}$' THEN RETURN false; END IF;
 IF identity.lock_owned_binding(r,u,b,true) IS NOT TRUE THEN RETURN false; END IF;
 IF provider='manual' THEN
   PERFORM pg_advisory_xact_lock(hashtextextended(encode(sha256(convert_to(credential,'UTF8')),'hex'),0));
   RETURN s ~ '^98[0-9]{16}$' AND EXISTS(SELECT FROM identity.live_session WHERE run_id=r AND user_id=u
       AND session_hash=encode(sha256(convert_to(credential,'UTF8')),'hex'))
     AND EXISTS(SELECT FROM identity.web_taiko_bindings WHERE run_id=r AND id=b AND user_id=u
       AND source='manual' AND manual_account_id=s AND taiko_id=s);
 END IF;
 RETURN s !~ '^98[0-9]{16}$' AND identity.source_owner(r,u,credential,b,s,provider);
END $$;
ALTER FUNCTION identity.viewer_lease(uuid,numeric,numeric,text,text,text) OWNER TO da2_identity_owner;
REVOKE ALL ON FUNCTION identity.viewer_lease(uuid,numeric,numeric,text,text,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION identity.viewer_lease(uuid,numeric,numeric,text,text,text) TO da2_score_owner;

GRANT USAGE ON SCHEMA da2_endpoint TO da2_identity_owner,da2_score_owner;
GRANT EXECUTE ON FUNCTION da2_endpoint.authorized_run() TO da2_identity_owner,da2_score_owner;
GRANT EXECUTE ON FUNCTION identity.lock_owned_binding(uuid,numeric,numeric,boolean) TO da2_identity_app;
GRANT SELECT,INSERT ON score.native_origin TO da2_score_owner;
CREATE OR REPLACE FUNCTION score.viewer_lease(u numeric,b numeric,s text,provider text,credential text,admit boolean)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE r uuid:=da2_endpoint.authorized_run(); k text:='score/'||encode(sha256(convert_to(s,'UTF8')),'hex');
        typ text; baseline text;
BEGIN
 IF session_user<>'taiko_sync' OR r IS NULL OR admit IS NULL
 OR identity.viewer_lease(r,u,b,s,provider,credential) IS NOT TRUE
 OR EXISTS(SELECT FROM score.taiko_source_lifecycle WHERE run_id=r AND taiko_id=s)
 THEN RAISE EXCEPTION 'inactive binding'; END IF;
 IF NOT admit THEN RETURN 'verified'; END IF;
 SELECT kind INTO typ FROM score.source WHERE run_id=r AND partition_key=k AND source_id=s;
 IF typ='managed' THEN RETURN typ; END IF;
 IF typ='current_only' THEN
   SELECT c.digest INTO baseline FROM score.current_seal c JOIN score.observation o
     USING(run_id,partition_key,source_id,revision,digest)
     JOIN score.raw_record a USING(run_id,partition_key,source_id,digest)
    WHERE c.run_id=r AND c.partition_key=k AND c.source_id=s AND o.ordinal=0 AND o.logical_name='current'
      AND coalesce(o.source_account,s)=s AND convert_from(a.original_bytes,'UTF8')::jsonb #>> '{profile,userid}'=s;
   IF baseline IS NULL THEN RAISE EXCEPTION 'unverified baseline'; END IF;
 ELSIF typ IS NOT NULL OR EXISTS(SELECT FROM score.source WHERE source_id=s)
    OR EXISTS(SELECT FROM score.deleted_bundle WHERE source_id=s) THEN RAISE EXCEPTION 'excluded source';
 END IF;
 INSERT INTO score.native_origin(run_id,partition_key,source_id,baseline_digest) VALUES(r,k,s,baseline);
 IF typ='current_only' THEN
   UPDATE score.source SET kind='managed' WHERE run_id=r AND partition_key=k AND source_id=s;
 END IF;
 RETURN coalesce(typ,'new');
END $$;
ALTER FUNCTION score.viewer_lease(numeric,numeric,text,text,text,boolean) OWNER TO da2_score_owner;
REVOKE ALL ON FUNCTION score.viewer_lease(numeric,numeric,text,text,text,boolean) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION score.viewer_lease(numeric,numeric,text,text,text,boolean) TO da2_score_app;
DROP POLICY IF EXISTS sync_login ON score.wahlap_credential;
CREATE POLICY sync_login ON score.wahlap_credential FOR SELECT TO da2_score_app
 USING(session_user='taiko_sync' AND run_id=da2_endpoint.authorized_run());
DROP POLICY IF EXISTS sync_origin ON score.native_origin;
CREATE POLICY sync_origin ON score.native_origin TO da2_score_owner
 USING(session_user='taiko_sync' AND run_id=da2_endpoint.authorized_run());
GRANT USAGE ON SEQUENCE score.viewer_lock_seq TO da2_score_app;
COMMIT;
