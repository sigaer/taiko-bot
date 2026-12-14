CREATE TABLE compute.input_revision (
 run_id uuid REFERENCES compute.migration_run, locator text, format text NOT NULL CHECK(format IN ('document','index','sequence')),
 digest text NOT NULL, byte_size bigint NOT NULL CHECK(byte_size>0), rows integer NOT NULL CHECK(rows>0),
 PRIMARY KEY(run_id,locator)
);
CREATE TABLE compute.input_row (
 run_id uuid,locator text,ordinal integer,chart_id text,attributes jsonb NOT NULL,
 PRIMARY KEY(run_id,locator,ordinal),FOREIGN KEY(run_id,locator) REFERENCES compute.input_revision
);
CREATE INDEX chart_lookup ON compute.input_row(run_id,locator,chart_id);
GRANT SELECT ON compute.migration_run,compute.input_revision,compute.input_row TO da2_compute_app;
GRANT SELECT,INSERT ON compute.input_revision,compute.input_row TO da2_compute_loader;
