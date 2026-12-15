-- Use the admin transaction for the title, affected showcases and audit record together.
GRANT USAGE ON SCHEMA product,identity TO da2_admin_app;
CREATE POLICY viewer_titles ON product.taiko_custom_titles TO da2_admin_app
 USING (run_id=da2_endpoint.authorized_run() AND session_user='taiko_viewer');
GRANT SELECT,INSERT,UPDATE(title_name,title_key,song_id,difficulty_level,achievement_type,updated_at),DELETE
 ON product.taiko_custom_titles TO da2_admin_app;
CREATE SEQUENCE product.custom_title_seq;
ALTER SEQUENCE product.custom_title_seq OWNER TO da2_product_owner;
SELECT setval('product.custom_title_seq', coalesce(max(id),0)::bigint+1,false) FROM product.taiko_custom_titles;
GRANT USAGE ON SEQUENCE product.custom_title_seq TO da2_admin_app;
CREATE POLICY viewer_showcase ON identity.web_taiko_binding_mydon_showcase_titles TO da2_admin_app
 USING (run_id=da2_endpoint.authorized_run() AND session_user='taiko_viewer');
GRANT SELECT(run_id,title_name),UPDATE(title_name),DELETE
 ON identity.web_taiko_binding_mydon_showcase_titles TO da2_admin_app;

CREATE TABLE admin.alias_history (
 run_id uuid REFERENCES admin.migration_run, ordinal integer NOT NULL,
 entry jsonb NOT NULL CHECK(jsonb_typeof(entry)='object'), PRIMARY KEY(run_id,ordinal)
);
ALTER TABLE admin.alias_history OWNER TO da2_admin_owner;
ALTER TABLE admin.alias_history ENABLE ROW LEVEL SECURITY;
CREATE POLICY viewer_history ON admin.alias_history FOR SELECT TO da2_admin_app
 USING (run_id=da2_endpoint.authorized_run());
GRANT SELECT ON admin.alias_history TO da2_admin_app;
