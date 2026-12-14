-- The binding loader must set the exact input run for both RLS policies.
GRANT SELECT,INSERT ON principal.bind,principal.taiko_bind_identity_state TO da2_principal_loader;
