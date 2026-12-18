CREATE TABLE score.hiroba_cooldown (
 run_id uuid REFERENCES score.migration_run,source_id text,acquired_epoch bigint NOT NULL,PRIMARY KEY(run_id,source_id)
);
ALTER TABLE score.hiroba_cooldown ENABLE ROW LEVEL SECURITY;
CREATE POLICY runtime ON score.hiroba_cooldown TO da2_score_app USING (run_id=current_setting('taiko.run_id')::uuid);
GRANT SELECT,INSERT,UPDATE,DELETE ON score.hiroba_cooldown TO da2_score_app;
