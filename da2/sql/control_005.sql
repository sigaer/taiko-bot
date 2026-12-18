CREATE TABLE control.job_schedule (
    run_id uuid PRIMARY KEY REFERENCES control.recommendation,
    catalog_hour smallint NOT NULL CHECK(catalog_hour BETWEEN 0 AND 23),
    catalog_minute smallint NOT NULL CHECK(catalog_minute BETWEEN 0 AND 59),
    timezone text NOT NULL CHECK(timezone='Asia/Shanghai'),
    retry_seconds double precision NOT NULL CHECK(retry_seconds>0 AND retry_seconds<'Infinity')
);
-- Retain the previous fixed schedule for existing policies. No implicit dispatch targets.
INSERT INTO control.job_schedule SELECT run_id,9,42,'Asia/Shanghai',30 FROM control.recommendation;
GRANT SELECT ON control.job_schedule TO da2_control_app;
GRANT SELECT,INSERT ON control.job_schedule TO da2_control_loader;
DO $$
DECLARE
    rel text;
BEGIN
    FOREACH rel IN ARRAY ARRAY['recommendation','sync_target','job_schedule'] LOOP
        EXECUTE format('ALTER TABLE control.%I ENABLE ROW LEVEL SECURITY',rel);
        EXECUTE format('CREATE POLICY active_run ON control.%I TO da2_control_app,da2_control_loader
                        USING (run_id=current_setting(''taiko.run_id'')::uuid)',rel);
    END LOOP;
END $$;
