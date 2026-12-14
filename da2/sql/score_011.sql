CREATE TABLE score.daily_measurement (
 run_id uuid,partition_key text,source_id text,namespace text,day date,payload jsonb NOT NULL,
 PRIMARY KEY(run_id,partition_key,source_id,namespace,day),
 FOREIGN KEY(run_id,partition_key,source_id) REFERENCES score.source
);
ALTER TABLE score.daily_measurement ENABLE ROW LEVEL SECURITY;
CREATE POLICY loader ON score.daily_measurement TO da2_score_loader USING (true);
CREATE POLICY runtime ON score.daily_measurement TO da2_score_app USING
 (run_id=current_setting('taiko.run_id')::uuid AND partition_key IN
  (SELECT p.partition_key FROM score.partition p WHERE p.run_id=current_setting('taiko.run_id')::uuid AND p.status='verified'));
GRANT SELECT, INSERT, UPDATE ON score.daily_measurement TO da2_score_app;
GRANT SELECT, INSERT ON score.daily_measurement TO da2_score_loader;
