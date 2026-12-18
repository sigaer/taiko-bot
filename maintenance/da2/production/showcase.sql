-- Narrow projection of the existing MyDon display fields. No login or ownership data.
BEGIN;
CREATE OR REPLACE VIEW catalog.mydon_showcase WITH (security_barrier=true) AS
 SELECT b.taiko_id,b.mydon_showcase_layout,t.title_name,t.slot_index,t.id
 FROM identity.web_taiko_bindings b
 LEFT JOIN identity.web_taiko_binding_mydon_showcase_titles t
   ON t.run_id=b.run_id AND t.binding_id=b.id
 WHERE b.run_id=da2_endpoint.authorized_run() AND session_user='taiko_bot'
 AND NOT EXISTS (SELECT FROM identity.web_taiko_binding_revocations x
                 WHERE x.run_id=b.run_id AND x.binding_id=b.id);
GRANT SELECT ON catalog.mydon_showcase TO da2_catalog_app;
COMMIT;
