-- Token refresh uses the same source journal and origin rules as native writes.
BEGIN;
CREATE OR REPLACE FUNCTION score.admit_public(fingerprint text,sid text) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE r uuid:=da2_endpoint.authorized_run(); k text:='score/'||encode(sha256(convert_to(sid,'UTF8')),'hex');
        typ text; baseline text;
BEGIN
 IF session_user <> 'taiko_bot' OR r IS NULL OR r IS DISTINCT FROM current_setting('taiko.run_id')::uuid
    OR coalesce(fingerprint,'') !~ '^[0-9a-f]{64}$' OR sid IS NULL OR sid !~ '^[0-9]{1,25}$'
    OR sid ~ '^98[0-9]{16}$' THEN RAISE EXCEPTION 'invalid native scope'; END IF;
 PERFORM pg_advisory_xact_lock(hashtextextended('score/'||r||'/'||sid,0));
 PERFORM 1 FROM score.public_score_tokens WHERE run_id=r AND token_hash=fingerprint AND taiko_id=sid FOR UPDATE;
 IF NOT FOUND OR EXISTS(SELECT FROM score.taiko_source_lifecycle WHERE run_id=r AND taiko_id=sid)
 OR EXISTS(SELECT FROM score.source s JOIN score.tombstone t USING(run_id,partition_key,source_id)
           WHERE s.run_id=r AND s.source_id=sid AND NOT s.current_present AND t.logical_name='current')
 THEN RAISE EXCEPTION 'native source not active'; END IF;
 SELECT kind INTO typ FROM score.source WHERE run_id=r AND partition_key=k AND source_id=sid;
 IF typ='managed' THEN RETURN typ; END IF;
 IF typ='current_only' THEN
    SELECT c.digest INTO baseline FROM score.current_seal c JOIN score.observation o
       USING(run_id,partition_key,source_id,revision,digest)
       JOIN score.raw_record b USING(run_id,partition_key,source_id,digest)
       WHERE c.run_id=r AND c.partition_key=k AND c.source_id=sid AND o.ordinal=0
       AND o.logical_name='current' AND coalesce(o.writer_source,'wahlap') IN ('wahlap','hiroba')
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
ALTER FUNCTION score.admit_public(text,text) OWNER TO da2_score_owner;
REVOKE ALL ON FUNCTION score.admit_public(text,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION score.admit_public(text,text) TO da2_score_app;

CREATE TABLE IF NOT EXISTS score.credential_nonce (
 run_id uuid NOT NULL, client text NOT NULL, jti text NOT NULL, expires bigint NOT NULL,
 PRIMARY KEY(run_id,client,jti)
);
ALTER TABLE score.credential_nonce OWNER TO da2_score_owner;
ALTER TABLE score.credential_nonce ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS nonce_worker ON score.credential_nonce;
CREATE POLICY nonce_worker ON score.credential_nonce TO da2_score_app
 USING(session_user='taiko_worker' AND run_id=da2_endpoint.authorized_run());
REVOKE ALL ON score.credential_nonce FROM PUBLIC;
GRANT SELECT,INSERT,DELETE ON score.credential_nonce TO da2_score_app;
COMMIT;
