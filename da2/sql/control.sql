CREATE TABLE control.recommendation (
 run_id uuid PRIMARY KEY REFERENCES control.migration_run, version text NOT NULL,
 policy text NOT NULL CHECK(policy IN ('r3-v1','0.40.1')),
 debounce_seconds double precision NOT NULL CHECK(debounce_seconds>0 AND debounce_seconds<'Infinity'),
 max_wait_seconds double precision NOT NULL CHECK(max_wait_seconds>0 AND max_wait_seconds<'Infinity')
);
CREATE TABLE control.sync_target (
 run_id uuid REFERENCES control.migration_run,ordinal integer NOT NULL,id text,label text NOT NULL,description text NOT NULL,
 kind text NOT NULL CHECK(kind='local'),timeout_ms integer NOT NULL CHECK(timeout_ms>0),
 PRIMARY KEY(run_id,id),UNIQUE(run_id,ordinal)
);
GRANT SELECT ON control.migration_run,control.recommendation,control.sync_target TO da2_control_app;
GRANT SELECT,INSERT ON control.recommendation,control.sync_target TO da2_control_loader;
