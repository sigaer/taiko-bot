-- Only the receipt proof, never the player's batch, binding, watch list or credentials.
CREATE TABLE archive.delivery_proof (
 run_id uuid NOT NULL, partition_key text NOT NULL,
 ledger_runtime text NOT NULL, delivery bigint NOT NULL,
 digest text NOT NULL CHECK(digest ~ '^[0-9a-f]{64}$'),
 portfolio_hash text NOT NULL CHECK(portfolio_hash ~ '^[0-9a-f]{64}$'),
 practice_hash text NOT NULL CHECK(practice_hash ~ '^[0-9a-f]{64}$'),
 action_count integer NOT NULL CHECK(action_count>0),
 watch_count integer NOT NULL CHECK(watch_count>=0),
 PRIMARY KEY(run_id,partition_key), UNIQUE(run_id,digest),
 FOREIGN KEY(run_id,partition_key) REFERENCES archive.partition
);
GRANT SELECT,INSERT ON archive.delivery_proof TO da2_archive_loader;
