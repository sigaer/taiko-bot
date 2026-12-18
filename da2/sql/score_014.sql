-- A verified current projection is not a complete publication. Only the loader
-- can create the immutable seal, and only for an existing promotion receipt.
CREATE TABLE score.current_seal (
    run_id uuid NOT NULL,
    partition_key text NOT NULL,
    source_id text NOT NULL,
    revision text NOT NULL,
    digest text NOT NULL,
    origin text NOT NULL CHECK(origin IN ('headless','managed_current_only')),
    sealed_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(run_id,partition_key),
    FOREIGN KEY(run_id,partition_key) REFERENCES score.promotion,
    FOREIGN KEY(run_id,partition_key,source_id,digest) REFERENCES score.raw_record,
    CHECK ((origin='headless' AND revision='legacy') OR
           (origin='managed_current_only' AND revision ~ '^[0-9a-f]{32}$'))
);
ALTER TABLE score.current_seal ENABLE ROW LEVEL SECURITY;
CREATE POLICY loader ON score.current_seal TO da2_score_loader USING(true);
CREATE POLICY runtime ON score.current_seal FOR SELECT TO da2_score_app
    USING(run_id=current_setting('taiko.run_id')::uuid);
GRANT SELECT,INSERT ON score.current_seal TO da2_score_loader;
GRANT SELECT ON score.current_seal TO da2_score_app;

CREATE FUNCTION score.unsealed(r uuid, k text) RETURNS boolean
LANGUAGE sql STABLE SECURITY INVOKER SET search_path=pg_catalog AS $$
    SELECT r=current_setting('taiko.run_id')::uuid AND NOT EXISTS (
        SELECT 1 FROM score.current_seal WHERE run_id=r AND partition_key=k)
$$;
REVOKE ALL ON FUNCTION score.unsealed FROM PUBLIC;
GRANT EXECUTE ON FUNCTION score.unsealed TO da2_score_app;

DO $$
DECLARE t text;
BEGIN
 FOREACH t IN ARRAY ARRAY['partition','source','raw_record','material','commit_record','head',
    'observation','chart_score','field_value','merge_input','tombstone','source_gap','daily_measurement']
 LOOP
    EXECUTE format('CREATE POLICY block_sealed_insert ON score.%I AS RESTRICTIVE FOR INSERT
        TO da2_score_app WITH CHECK(score.unsealed(run_id,partition_key))',t);
    EXECUTE format('CREATE POLICY block_sealed_update ON score.%I AS RESTRICTIVE FOR UPDATE
        TO da2_score_app USING(score.unsealed(run_id,partition_key))
        WITH CHECK(score.unsealed(run_id,partition_key))',t);
 END LOOP;
END $$;
CREATE POLICY loader_owns_projection ON score.source AS RESTRICTIVE FOR INSERT
    TO da2_score_app WITH CHECK(kind='managed');
CREATE POLICY loader_owns_kind ON score.source AS RESTRICTIVE FOR UPDATE
    TO da2_score_app WITH CHECK(kind='managed');
