CREATE TABLE growth.ledger_row (
 run_id uuid,partition_key text,relation_name text,ordinal bigint,digest text NOT NULL,original_bytes bytea NOT NULL,
 PRIMARY KEY(run_id,partition_key,relation_name,ordinal), FOREIGN KEY(run_id,partition_key) REFERENCES growth.partition,
 CHECK(encode(sha256(original_bytes),'hex')=digest)
);
GRANT SELECT,INSERT ON growth.ledger_row TO da2_growth_loader;
CREATE TABLE growth.ledger_source (
 source_run uuid NOT NULL, partition_key text NOT NULL, projected_hash text NOT NULL, rows bigint NOT NULL,
 run_id uuid DEFAULT current_setting('taiko.run_id')::uuid PRIMARY KEY REFERENCES growth.migration_run,
 FOREIGN KEY(source_run,partition_key) REFERENCES growth.partition
);
ALTER TABLE growth.ledger_source ENABLE ROW LEVEL SECURITY;
CREATE POLICY runtime ON growth.ledger_source TO da2_growth_app USING (run_id=current_setting('taiko.run_id')::uuid);
GRANT SELECT,INSERT ON growth.ledger_source TO da2_growth_app;
