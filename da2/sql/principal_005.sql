-- Retain the original encrypted field inside a host-encrypted record. No application grant.
CREATE TABLE principal.hiroba_envelope (
 run_id uuid NOT NULL, partition_key text NOT NULL, secret_ref text NOT NULL,
 ciphertext bytea NOT NULL CHECK(octet_length(ciphertext)>0),
 PRIMARY KEY(run_id,secret_ref),
 FOREIGN KEY(run_id,partition_key) REFERENCES principal.partition
);
ALTER TABLE principal.hiroba_envelope ENABLE ROW LEVEL SECURITY;
CREATE POLICY loader ON principal.hiroba_envelope TO da2_principal_loader
 USING (run_id=current_setting('taiko.run_id')::uuid);
GRANT SELECT,INSERT ON principal.hiroba_envelope,principal.web_hiroba_credentials TO da2_principal_loader;
CREATE POLICY loader ON principal.web_hiroba_credentials TO da2_principal_loader
 USING (run_id=current_setting('taiko.run_id')::uuid);
