-- Restrict the cluster identity probe to repository roles. No pg_control_system grant.
CREATE SCHEMA da2_endpoint AUTHORIZATION CURRENT_USER;
REVOKE ALL ON SCHEMA da2_endpoint FROM PUBLIC;
CREATE FUNCTION da2_endpoint.system_id() RETURNS text LANGUAGE sql STABLE SECURITY DEFINER
 SET search_path = pg_catalog AS $$
 SELECT system_identifier::text FROM pg_catalog.pg_control_system()
$$;
REVOKE ALL ON FUNCTION da2_endpoint.system_id() FROM PUBLIC;
DO $$
DECLARE d text;
BEGIN
 FOREACH d IN ARRAY ARRAY['score','principal','growth','catalog','portfolio','compute','control',
                          'identity','product','annual','community','ugc','admin']
 LOOP
   EXECUTE format('GRANT USAGE ON SCHEMA da2_endpoint TO %I','da2_'||d||'_app');
   EXECUTE format('GRANT EXECUTE ON FUNCTION da2_endpoint.system_id() TO %I','da2_'||d||'_app');
 END LOOP;
END $$;
