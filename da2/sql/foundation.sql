-- Substitution only for a closed set of domain identifiers. Installed as the NOLOGIN owner.
CREATE TABLE @.schema_history (
 version integer PRIMARY KEY, checksum text NOT NULL, applied_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE @.migration_run (
 run_id uuid PRIMARY KEY, source_system text NOT NULL, source_snapshot text NOT NULL,
 mapping_version text NOT NULL, schema_version integer NOT NULL REFERENCES @.schema_history,
 created_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE(source_system,source_snapshot,mapping_version,schema_version)
);
CREATE TABLE @.partition (
 run_id uuid REFERENCES @.migration_run, partition_key text,
 expected_count bigint NOT NULL, imported_count bigint NOT NULL DEFAULT 0,
 expected_hash text NOT NULL, actual_hash text, difference_count bigint NOT NULL DEFAULT 0,
 status text NOT NULL CHECK(status IN ('loading','verified','quarantined','failed')),
 updated_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY(run_id,partition_key),
 CHECK(status <> 'verified' OR (expected_count=imported_count AND actual_hash IS NOT NULL
     AND expected_hash=actual_hash AND difference_count=0))
);
CREATE TABLE @.difference (
 run_id uuid, partition_key text, issue text, digest text NOT NULL,
 seen_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY(run_id,partition_key,issue,digest),
 FOREIGN KEY(run_id,partition_key) REFERENCES @.partition
);
CREATE TABLE @.outbox (
 operation_id uuid PRIMARY KEY, aggregate_id text NOT NULL, sequence bigint NOT NULL,
 kind text NOT NULL, version integer NOT NULL, digest text NOT NULL, effect_ref text NOT NULL,
 status text NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','unknown','delivered')),
 UNIQUE(aggregate_id,sequence)
);
CREATE TABLE @.inbox (
 producer text, operation_id uuid, aggregate_id text NOT NULL, sequence bigint NOT NULL,
 digest text NOT NULL, applied_at timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY(producer,operation_id), UNIQUE(producer,aggregate_id,sequence)
);
GRANT SELECT,INSERT ON @.migration_run,@.difference TO da2_@_loader;
GRANT SELECT,INSERT,UPDATE ON @.partition TO da2_@_loader;
GRANT SELECT ON @.schema_history TO da2_@_loader;
GRANT SELECT,INSERT ON @.inbox,@.outbox TO da2_@_app;
GRANT UPDATE(status) ON @.outbox TO da2_@_app;
