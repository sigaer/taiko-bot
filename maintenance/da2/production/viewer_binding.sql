BEGIN;
CREATE SEQUENCE IF NOT EXISTS identity.taiko_binding_id_seq;
ALTER SEQUENCE identity.taiko_binding_id_seq OWNER TO da2_identity_owner;
SELECT setval('identity.taiko_binding_id_seq',greatest((SELECT last_value+1 FROM identity.taiko_binding_id_seq),
 (SELECT coalesce(max(id),0)+1 FROM identity.web_taiko_bindings),
 (SELECT coalesce(max(binding_id),0)+1 FROM identity.web_taiko_binding_revocations))::bigint,false);
GRANT USAGE ON SEQUENCE identity.taiko_binding_id_seq TO da2_identity_app;
COMMIT;
