CREATE TABLE score.promotion (
 run_id uuid, partition_key text, source_run uuid NOT NULL, original_hash text NOT NULL,
 promoted_at timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY(run_id,partition_key),
 FOREIGN KEY(run_id,partition_key) REFERENCES score.partition,
 FOREIGN KEY(source_run,partition_key) REFERENCES score.partition,
 CHECK(run_id<>source_run)
);
GRANT SELECT, INSERT ON score.promotion TO da2_score_loader;
