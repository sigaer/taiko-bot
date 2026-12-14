CREATE TABLE principal.web_hiroba_credentials (
 taiko_no text NOT NULL,configured_by_qq text,
 run_id uuid NOT NULL DEFAULT current_setting('taiko.run_id')::uuid,
 secret_ref text NOT NULL,PRIMARY KEY(run_id,taiko_no)
);
ALTER TABLE principal.web_hiroba_credentials ENABLE ROW LEVEL SECURITY;
CREATE POLICY runtime ON principal.web_hiroba_credentials TO da2_principal_app USING(run_id=current_setting('taiko.run_id')::uuid);
GRANT SELECT(taiko_no,configured_by_qq),DELETE ON principal.web_hiroba_credentials TO da2_principal_app;
