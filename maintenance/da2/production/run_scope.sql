-- Applied only by wave3_verify on a pinned, closed production cluster.
CREATE TABLE da2_endpoint.business_grant (
 login name PRIMARY KEY, run_id uuid NOT NULL, authorized_at timestamptz NOT NULL DEFAULT now()
);
REVOKE ALL ON da2_endpoint.business_grant FROM PUBLIC;
CREATE FUNCTION da2_endpoint.authorized_run() RETURNS uuid LANGUAGE sql STABLE SECURITY DEFINER
 SET search_path=pg_catalog AS $$
 SELECT CASE WHEN session_user='taiko_db_admin' THEN nullif(current_setting('taiko.run_id',true),'')::uuid
 ELSE (SELECT run_id FROM da2_endpoint.business_grant WHERE login=session_user) END
$$;
REVOKE ALL ON FUNCTION da2_endpoint.authorized_run() FROM PUBLIC;
DO $$
DECLARE d text; a name; r record;
BEGIN
 FOREACH d IN ARRAY ARRAY['score','principal','growth','catalog','portfolio','compute','control',
                          'identity','product','annual','community','ugc','admin']
 LOOP
   a := 'da2_'||d||'_app';
   EXECUTE format('GRANT EXECUTE ON FUNCTION da2_endpoint.authorized_run() TO %I',a);
   FOR r IN SELECT c.oid::regclass AS rel,c.relrowsecurity AS secured FROM pg_class c
      JOIN pg_attribute x ON x.attrelid=c.oid AND x.attname='run_id' AND NOT x.attisdropped
      WHERE c.relnamespace=d::regnamespace AND c.relkind='r'
      AND (has_any_column_privilege(a,c.oid,'SELECT,INSERT,UPDATE') OR has_table_privilege(a,c.oid,'DELETE'))
   LOOP
      IF NOT r.secured THEN
        EXECUTE format('ALTER TABLE %s ENABLE ROW LEVEL SECURITY',r.rel);
        EXECUTE format('CREATE POLICY closed_loader ON %s TO %I USING(true)',r.rel,'da2_'||d||'_loader');
        EXECUTE format('CREATE POLICY closed_app ON %s TO %I USING(true)',r.rel,a);
      END IF;
      EXECUTE format('CREATE POLICY pinned_run ON %s AS RESTRICTIVE TO %I
          USING(run_id=(SELECT da2_endpoint.authorized_run()))
          WITH CHECK(run_id=(SELECT da2_endpoint.authorized_run()))',r.rel,a);
   END LOOP;
 END LOOP;
END $$;
