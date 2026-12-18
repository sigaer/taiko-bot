-- Read-only runtime metadata. The executable remains in the verified release.
CREATE TABLE catalog.rating_model(
 run_id uuid PRIMARY KEY REFERENCES catalog.release,
 model text NOT NULL,
 artifact_hash text NOT NULL CHECK(artifact_hash ~ '^[a-f0-9]{64}$'),
 calibration_hash text NOT NULL,
 calibration_bytes bytea NOT NULL CHECK(encode(sha256(calibration_bytes),'hex')=calibration_hash)
);
CREATE TABLE catalog.rating_parameter(
 run_id uuid REFERENCES catalog.rating_model, name text NOT NULL,
 value double precision NOT NULL CHECK(value > '-Infinity'::float8 AND value < 'Infinity'::float8),
 PRIMARY KEY(run_id,name)
);
GRANT SELECT,INSERT ON catalog.rating_model,catalog.rating_parameter TO da2_catalog_loader;
GRANT SELECT(run_id,model,artifact_hash,calibration_hash) ON catalog.rating_model TO da2_catalog_app;
GRANT SELECT ON catalog.rating_parameter TO da2_catalog_app;
