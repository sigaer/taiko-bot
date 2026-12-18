-- Run through wave5.py only. Require RLS and scope support read access to confirmed partitions.
DO $$
DECLARE n text;
BEGIN
 IF current_database()<>'taiko_da2_wave5' OR session_user<>'taiko_db_admin'
   OR (SELECT count(*) FROM da2_endpoint.business_grant WHERE run_id='b19487b5-992e-466c-8851-c7fab839db21')<>5
 THEN RAISE EXCEPTION 'incorrect trial scope'; END IF;
 FOREACH n IN ARRAY ARRAY['web_support_ticket_messages','web_support_tickets'] LOOP
    IF NOT (SELECT relrowsecurity FROM pg_class WHERE oid=('community.'||n)::regclass)
    THEN RAISE EXCEPTION 'RLS required'; END IF;
    EXECUTE format('DROP POLICY IF EXISTS scoped_ticket_reads ON community.%I',n);
    EXECUTE format('CREATE POLICY scoped_ticket_reads ON community.%I FOR SELECT TO da2_community_app USING
        (run_id=da2_endpoint.authorized_run() AND partition_key IN
          (SELECT p.partition_key FROM community.partition p WHERE p.run_id=da2_endpoint.authorized_run()
            AND p.status=''verified''))',n);
 END LOOP;
END $$;
GRANT SELECT(id,run_id,user_id,title,category,content,contact,status,mail_status,created_at,updated_at,user_last_read_at)
 ON community.web_support_tickets TO da2_community_app;
GRANT SELECT(run_id,ticket_id,author_role,created_at)
 ON community.web_support_ticket_messages TO da2_community_app;
