CREATE TABLE growth.rule_config (
 run_id uuid REFERENCES growth.migration_run, name text, digest text NOT NULL, payload jsonb NOT NULL,
 PRIMARY KEY(run_id,name)
);
ALTER TABLE growth.rule_config ENABLE ROW LEVEL SECURITY;
CREATE POLICY runtime ON growth.rule_config TO da2_growth_app USING (run_id=current_setting('taiko.run_id')::uuid);
CREATE POLICY load ON growth.rule_config TO da2_growth_loader USING (true);
GRANT SELECT ON growth.rule_config TO da2_growth_app;
GRANT SELECT,INSERT ON growth.rule_config TO da2_growth_loader;
