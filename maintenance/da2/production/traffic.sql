-- Only the existing Viewer source. No raw request table or history deletion.
CREATE SEQUENCE IF NOT EXISTS admin.traffic_minute_seq START 1000000001;
GRANT USAGE ON SEQUENCE admin.traffic_minute_seq TO da2_admin_app;
DO $$
DECLARE t regclass;
BEGIN
 FOREACH t IN ARRAY ARRAY['admin.web_admin_ingest_state'::regclass,'admin.web_admin_access_rollups'::regclass] LOOP
   IF NOT (SELECT relrowsecurity FROM pg_class WHERE oid=t) THEN RAISE EXCEPTION 'RLS required'; END IF;
   EXECUTE format('DROP POLICY IF EXISTS viewer_traffic ON %s',t);
   EXECUTE format('CREATE POLICY viewer_traffic ON %s TO da2_admin_app USING
     (run_id=da2_endpoint.authorized_run() AND source_key=''viewer_access_v2'' AND partition_key IN
      (SELECT partition_key FROM admin.partition WHERE run_id=da2_endpoint.authorized_run() AND status=''verified''))',t);
 END LOOP;
END $$;
GRANT SELECT,INSERT,UPDATE(state_json,updated_at) ON admin.web_admin_ingest_state TO da2_admin_app;
GRANT SELECT,INSERT,UPDATE(metric_count,pv_count,uv_count,home_pv_count,extra_json,updated_at)
 ON admin.web_admin_access_rollups TO da2_admin_app;
