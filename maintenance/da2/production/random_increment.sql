BEGIN;
CREATE TABLE catalog.random_v2_increment (
  run_id uuid NOT NULL REFERENCES catalog.random_v2(run_id),
  model text NOT NULL,
  song_id integer NOT NULL CHECK (song_id > 0),
  difficulty text NOT NULL CHECK (difficulty IN ('hard','oni','edit')),
  result jsonb NOT NULL CHECK (jsonb_typeof(result) = 'object'),
  created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY(run_id,model,song_id,difficulty)
);
ALTER TABLE catalog.random_v2_increment ENABLE ROW LEVEL SECURITY;
CREATE POLICY published ON catalog.random_v2_increment FOR SELECT TO da2_catalog_app
  USING (run_id = da2_endpoint.authorized_run());
GRANT SELECT ON catalog.random_v2_increment TO da2_catalog_app;
COMMIT;
