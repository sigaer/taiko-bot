CREATE TABLE catalog.growth_model (
 run_id uuid PRIMARY KEY REFERENCES catalog.release,
 artifact_identity text NOT NULL CHECK(artifact_identity ~ '^[0-9a-f]{64}$'),
 model_revision text NOT NULL CHECK(model_revision ~ '^[0-9a-f]{64}$')
);
GRANT SELECT,INSERT ON catalog.growth_model TO da2_catalog_loader;
GRANT SELECT ON catalog.growth_model TO da2_catalog_app;
