-- Owner-approved native update. A preserved seal remains available to the
-- archive. Only a verified first publication can supersede it for runtime reads.
BEGIN;
CREATE TABLE IF NOT EXISTS score.native_origin (
 run_id uuid NOT NULL, partition_key text NOT NULL, source_id text NOT NULL,
 baseline_digest text, admitted_at timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY(run_id,partition_key), UNIQUE(run_id,source_id)
);
REVOKE ALL ON score.native_origin FROM PUBLIC;
ALTER TABLE score.native_origin ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS native_origin_read ON score.native_origin;
CREATE POLICY native_origin_read ON score.native_origin FOR SELECT TO da2_score_app
 USING(run_id=da2_endpoint.authorized_run());
GRANT SELECT ON score.native_origin TO da2_score_app;
DROP POLICY IF EXISTS active_seal ON score.current_seal;
CREATE POLICY active_seal ON score.current_seal AS RESTRICTIVE FOR SELECT TO da2_score_app
 USING(NOT EXISTS (SELECT FROM score.native_origin n WHERE n.run_id=current_seal.run_id
  AND n.partition_key=current_seal.partition_key AND n.source_id=current_seal.source_id
  AND n.baseline_digest=current_seal.digest));

-- First sync for a verified card. An empty inventory has no scores to
-- overwrite. A missing current with old files or a deletion is different.
CREATE OR REPLACE FUNCTION score.has_prior_score(sid text) RETURNS boolean
LANGUAGE sql STABLE SET search_path=pg_catalog AS $$
 SELECT EXISTS(SELECT FROM score.deleted_bundle WHERE source_id=sid)
     OR EXISTS(SELECT FROM score.deleted_file WHERE logical_name=sid||'data.json')
     OR EXISTS(
         SELECT FROM score.source s WHERE s.source_id=sid AND NOT (
           s.kind='manifest' AND NOT s.current_present AND sid ~ '^[0-9]{1,14}$'
           AND EXISTS (
             SELECT FROM score.source_gap g JOIN score.raw_record b USING(run_id,partition_key,source_id)
              WHERE (g.run_id,g.partition_key,g.source_id)=(s.run_id,s.partition_key,s.source_id)
                AND g.issue='wave3_withheld' AND g.reference=b.digest
                -- Inventory is [snapshot, card, files, disposition].
                AND convert_from(b.original_bytes,'UTF8')::jsonb ->> 1 = sid
                AND convert_from(b.original_bytes,'UTF8')::jsonb -> 2 = '{}'::jsonb)))
$$;
ALTER FUNCTION score.has_prior_score(text) OWNER TO da2_score_owner;
REVOKE ALL ON FUNCTION score.has_prior_score(text) FROM PUBLIC;

CREATE OR REPLACE FUNCTION score.admit_wahlap(actor text,sid text) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE r uuid:=da2_endpoint.authorized_run(); k text:='score/'||encode(sha256(convert_to(sid,'UTF8')),'hex');
        typ text; baseline text;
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
 SELECT kind INTO typ FROM score.source WHERE run_id=r AND partition_key=k AND source_id=sid;
 IF typ='managed' THEN RETURN typ; END IF;
 IF typ='current_only' THEN
    SELECT c.digest INTO baseline FROM score.current_seal c JOIN score.observation o
       USING(run_id,partition_key,source_id,revision,digest)
       JOIN score.raw_record b USING(run_id,partition_key,source_id,digest)
       WHERE c.run_id=r AND c.partition_key=k AND c.source_id=sid AND o.ordinal=0
       AND o.logical_name='current' AND coalesce(o.writer_source,'wahlap')='wahlap'
       AND coalesce(o.source_account,sid)=sid
       AND convert_from(b.original_bytes,'UTF8')::jsonb #>> '{profile,userid}'=sid;
    IF baseline IS NULL THEN RAISE EXCEPTION 'unverified baseline'; END IF;
 ELSIF typ IS NOT NULL OR score.has_prior_score(sid) THEN
    RAISE EXCEPTION 'excluded source';
 END IF;
 INSERT INTO score.native_origin(run_id,partition_key,source_id,baseline_digest) VALUES(r,k,sid,baseline);
 IF typ='current_only' THEN
    UPDATE score.source SET kind='managed' WHERE run_id=r AND partition_key=k AND source_id=sid;
 END IF;
 RETURN coalesce(typ,'new');
END $$;
REVOKE ALL ON FUNCTION score.admit_wahlap(text,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION score.admit_wahlap(text,text) TO da2_score_app;

CREATE TABLE IF NOT EXISTS score.wahlap_slot (
 run_id uuid NOT NULL, source_id text NOT NULL, acquired_at timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY(run_id,source_id)
);
ALTER TABLE score.wahlap_slot ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS bot_slot ON score.wahlap_slot;
CREATE POLICY bot_slot ON score.wahlap_slot TO da2_score_app USING (
 session_user='taiko_bot' AND run_id=da2_endpoint.authorized_run());
GRANT SELECT, INSERT, UPDATE ON score.wahlap_slot TO da2_score_app;

CREATE TABLE IF NOT EXISTS score.wahlap_credential (
 run_id uuid NOT NULL, version bigint GENERATED ALWAYS AS IDENTITY, envelope bytea NOT NULL,
 received_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY(run_id,version),
 CHECK(octet_length(envelope) BETWEEN 32 AND 8220)
);
ALTER TABLE score.wahlap_credential ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS service_read ON score.wahlap_credential;
CREATE POLICY service_read ON score.wahlap_credential FOR SELECT TO da2_score_app
 USING(session_user IN ('taiko_bot','taiko_worker') AND run_id=da2_endpoint.authorized_run());
DROP POLICY IF EXISTS service_insert ON score.wahlap_credential;
CREATE POLICY service_insert ON score.wahlap_credential FOR INSERT TO da2_score_app
 WITH CHECK(session_user='taiko_worker' AND run_id=da2_endpoint.authorized_run());
GRANT SELECT,INSERT ON score.wahlap_credential TO da2_score_app;
COMMIT;

-- Display metadata only. No cross-domain write grants.
CREATE OR REPLACE VIEW catalog.taiko_custom_titles WITH (security_barrier=true) AS
 SELECT id,title_name,title_key,song_id,difficulty_level,creator_type,creator_id,creator_name,source,
        group_id,group_name,created_at,updated_at,achievement_type
 FROM product.taiko_custom_titles WHERE run_id=da2_endpoint.authorized_run() AND session_user IN ('taiko_bot','taiko_viewer');
GRANT SELECT ON catalog.taiko_custom_titles TO da2_catalog_app;
