DO $$
DECLARE d text; t regclass; a name;
BEGIN
 FOREACH d IN ARRAY ARRAY['community','identity','ugc'] LOOP
   a := 'da2_'||d||'_app';
   EXECUTE format('CREATE TABLE IF NOT EXISTS %I.write_receipt(
    run_id uuid NOT NULL REFERENCES %I.migration_run, user_id numeric NOT NULL, nonce uuid NOT NULL,
    digest text NOT NULL CHECK (length(digest)=64), result bigint CHECK(result>0),
    PRIMARY KEY(run_id,user_id,nonce))',d,d);
   EXECUTE format('ALTER TABLE %I.write_receipt ENABLE ROW LEVEL SECURITY',d);
   EXECUTE format('DROP POLICY IF EXISTS scoped_receipt ON %I.write_receipt',d);
   EXECUTE format('CREATE POLICY scoped_receipt ON %I.write_receipt TO %I USING
    (run_id=da2_endpoint.authorized_run()) WITH CHECK(run_id=da2_endpoint.authorized_run())',d,a);
   EXECUTE format('GRANT SELECT,INSERT(run_id,user_id,nonce,digest),UPDATE(result) ON %I.write_receipt TO %I',d,a);
 END LOOP;
 FOREACH t IN ARRAY ARRAY['community.forum_moderation_logs'::regclass,
        'ugc.chart_ugc_moderation_logs'::regclass,'ugc.chart_tip_reports'::regclass] LOOP
   SELECT 'da2_'||relnamespace::regnamespace::text||'_app' INTO a FROM pg_class WHERE oid=t;
   EXECUTE format('DROP POLICY IF EXISTS scoped_write ON %s',t);
   EXECUTE format('CREATE POLICY scoped_write ON %s TO %I USING (run_id=da2_endpoint.authorized_run())
       WITH CHECK(run_id=da2_endpoint.authorized_run())',t,a);
 END LOOP;
END $$;
CREATE SEQUENCE IF NOT EXISTS community.thread_seq START 1000001;
CREATE SEQUENCE IF NOT EXISTS community.review_seq START 1000001;
CREATE SEQUENCE IF NOT EXISTS ugc.review_seq START 1000001;
GRANT USAGE ON SEQUENCE community.thread_seq,community.review_seq TO da2_community_app;
GRANT USAGE ON SEQUENCE ugc.review_seq TO da2_ugc_app;
GRANT INSERT,UPDATE(status,is_featured,is_locked,is_pinned,updated_at) ON community.forum_threads TO da2_community_app;
GRANT INSERT ON community.forum_moderation_logs TO da2_community_app;
GRANT INSERT ON ugc.chart_ugc_moderation_logs TO da2_ugc_app;
GRANT SELECT(run_id,tip_id,status),UPDATE(status,resolved_at,resolved_by_user_id) ON ugc.chart_tip_reports TO da2_ugc_app;

-- The trusted issuer is separate from the Viewer. A verified, one-use proof is mandatory.
CREATE TABLE IF NOT EXISTS identity.binding_proof (
 run_id uuid NOT NULL REFERENCES identity.migration_run, user_id numeric NOT NULL, binding_id numeric NOT NULL,
 taiko_id text NOT NULL, expires_at timestamptz NOT NULL, consumed_at timestamptz, PRIMARY KEY(run_id,binding_id)
);
ALTER TABLE identity.binding_proof ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS scoped_proof ON identity.binding_proof;
CREATE POLICY scoped_proof ON identity.binding_proof TO da2_identity_app USING(run_id=da2_endpoint.authorized_run());
CREATE OR REPLACE FUNCTION identity.consume_binding(p_user numeric,p_binding numeric,p_source text)
 RETURNS numeric LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE r uuid := da2_endpoint.authorized_run();
BEGIN
 PERFORM pg_advisory_xact_lock(hashtextextended(r::text||'/binding/'||p_user,0));
 PERFORM pg_advisory_xact_lock(hashtextextended(r::text||'/source/'||p_source,0));
 IF NOT EXISTS(SELECT FROM identity.web_user_accounts WHERE run_id=r AND id=p_user AND email_verified=1)
 OR EXISTS (SELECT FROM identity.web_taiko_bindings WHERE run_id=r AND (user_id=p_user OR taiko_id=p_source))
 THEN RAISE EXCEPTION 'invalid binding'; END IF;
 UPDATE identity.binding_proof SET consumed_at=now()
 WHERE run_id=r AND user_id=p_user AND binding_id=p_binding AND taiko_id=p_source
 AND consumed_at IS NULL AND expires_at>clock_timestamp();
 IF NOT FOUND THEN RAISE EXCEPTION 'unverified'; END IF;
 INSERT INTO identity.web_taiko_bindings(run_id,partition_key,id,user_id,taiko_id,source,is_current,
 mydon_showcase_layout,created_at,updated_at)
 VALUES(r,'runtime',p_binding,p_user,p_source,'wahlap',1,'full',localtimestamp,localtimestamp);
 RETURN p_binding;
END $$;
CREATE OR REPLACE FUNCTION identity.retire_binding(p_user numeric,p_binding numeric,p_nonce uuid)
 RETURNS numeric LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE r uuid := da2_endpoint.authorized_run(); b identity.web_taiko_bindings%ROWTYPE;
BEGIN
 PERFORM pg_advisory_xact_lock(hashtextextended(r::text||'/binding/'||p_user,0));
 SELECT * INTO STRICT b FROM identity.web_taiko_bindings WHERE run_id=r AND id=p_binding AND user_id=p_user
 AND is_current=1 AND source='wahlap' FOR UPDATE;
 IF (SELECT count(*) FROM identity.web_taiko_bindings WHERE run_id=r AND user_id=p_user)<>1
 THEN RAISE EXCEPTION 'multiple bindings'; END IF;
 INSERT INTO identity.web_taiko_binding_revocations(run_id,partition_key,operation_id,user_id,binding_id,
    taiko_id,source,remaining_count,created_at)
 VALUES(r,'runtime',replace(p_nonce::text,'-',''),p_user,b.id,b.taiko_id,b.source,0,localtimestamp);
 DELETE FROM identity.web_taiko_bindings WHERE run_id=r AND id=b.id;
 RETURN b.id;
END $$;
REVOKE ALL ON FUNCTION identity.consume_binding(numeric,numeric,text),identity.retire_binding(numeric,numeric,uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION identity.consume_binding(numeric,numeric,text),identity.retire_binding(numeric,numeric,uuid) TO da2_identity_app;
-- DA2 internal delivery. Never load fixtures or configure a public listener.
DO $$
DECLARE tbl text; role_name text; rel regclass;
BEGIN
 FOREACH tbl IN ARRAY ARRAY['community.web_support_tickets','community.web_support_ticket_messages',
   'product.web_developer_api_resources','product.web_developer_resource_grants',
   'product.web_developer_resource_grant_events'] LOOP
   rel := tbl::regclass;
   role_name := 'da2_'||split_part(tbl,'.',1)||'_app';
   IF NOT (SELECT relrowsecurity FROM pg_class WHERE oid=rel) THEN RAISE EXCEPTION 'RLS required'; END IF;
   EXECUTE format('DROP POLICY IF EXISTS business_access ON %s',rel);
   EXECUTE format('CREATE POLICY business_access ON %s TO %I USING
     (run_id=da2_endpoint.authorized_run() AND partition_key IN
       (SELECT p.partition_key FROM %I.partition p WHERE p.run_id=da2_endpoint.authorized_run()
         AND p.status=''verified'')) WITH CHECK(run_id=da2_endpoint.authorized_run() AND partition_key IN (SELECT p.partition_key FROM %I.partition p WHERE p.run_id=da2_endpoint.authorized_run() AND p.status=''verified'' ))',
     rel,role_name,split_part(tbl,'.',1),split_part(tbl,'.',1));
 END LOOP;
END $$;
CREATE SEQUENCE IF NOT EXISTS community.activity_seq START 1000000001;
CREATE SEQUENCE IF NOT EXISTS product.consent_seq START 1000000001;
GRANT USAGE ON SEQUENCE community.activity_seq TO da2_community_app;
GRANT USAGE ON SEQUENCE product.consent_seq TO da2_product_app;
GRANT INSERT,DELETE ON community.forum_user_blocks,community.forum_user_follows TO da2_community_app;
GRANT UPDATE(is_read) ON community.forum_notifications TO da2_community_app;
GRANT SELECT,INSERT,UPDATE(status,staff_last_read_at,user_last_read_at,updated_at)
 ON community.web_support_tickets TO da2_community_app;
GRANT SELECT,INSERT ON community.web_support_ticket_messages TO da2_community_app;
GRANT SELECT,INSERT ON product.web_developer_api_resources,product.web_developer_resource_grant_events TO da2_product_app;
GRANT SELECT,INSERT,UPDATE ON product.web_developer_resource_grants TO da2_product_app;
GRANT INSERT,UPDATE(status) ON product.web_developer_api_clients TO da2_product_app;
GRANT SELECT(taiko_id,run_id) ON identity.taiko_manual_accounts TO da2_identity_app;
