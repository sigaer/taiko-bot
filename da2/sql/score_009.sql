CREATE TABLE score.live_shard_source(
 scope_key text,source_run uuid NOT NULL,partition_key text NOT NULL,logical_hash text NOT NULL,
 rows bigint NOT NULL,projected_hash text NOT NULL,run_id uuid DEFAULT current_setting('taiko.run_id')::uuid,
 PRIMARY KEY(run_id,scope_key),FOREIGN KEY(source_run,partition_key) REFERENCES score.partition
);
ALTER TABLE score.live_shard_source ENABLE ROW LEVEL SECURITY;
CREATE POLICY runtime ON score.live_shard_source TO da2_score_app USING (
 run_id=current_setting('taiko.run_id')::uuid AND scope_key=current_setting('taiko.scope_key'));
GRANT SELECT,INSERT ON score.live_shard_source TO da2_score_app;
REVOKE UPDATE,DELETE ON score.live_chart,score.live_receipt FROM da2_score_app;
