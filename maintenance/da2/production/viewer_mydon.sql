-- Only the current production run and only the My Don controls.
BEGIN;
CREATE POLICY viewer_slots ON identity.web_taiko_binding_mydon_showcase_titles
 TO da2_identity_app USING (session_user='taiko_viewer' AND run_id=da2_endpoint.authorized_run());
GRANT SELECT,INSERT,DELETE ON identity.web_taiko_binding_mydon_showcase_titles TO da2_identity_app;
GRANT UPDATE(mydon_showcase_layout) ON identity.web_taiko_bindings TO da2_identity_app;
CREATE SEQUENCE identity.showcase_seq;
ALTER SEQUENCE identity.showcase_seq OWNER TO da2_identity_owner;
SELECT setval('identity.showcase_seq',coalesce(max(id),0)::bigint+1,false)
 FROM identity.web_taiko_binding_mydon_showcase_titles;
GRANT USAGE ON SEQUENCE identity.showcase_seq TO da2_identity_app;
-- Rendering needs achievement rules, never creator identifiers or group membership.
CREATE VIEW catalog.mydon_title_rules WITH (security_barrier=true) AS
 SELECT id,title_name,title_key,song_id,difficulty_level,achievement_type
 FROM product.taiko_custom_titles
 WHERE run_id=da2_endpoint.authorized_run() AND session_user='taiko_worker';
GRANT SELECT ON catalog.mydon_title_rules TO da2_catalog_app;
COMMIT;
