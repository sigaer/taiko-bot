DO $$
DECLARE d text; t regclass; a name;
BEGIN
 IF current_database()<>'taiko_da2_wave4' OR session_user<>'taiko_db_admin'
 OR (SELECT count(*) FROM da2_endpoint.business_grant WHERE run_id='e417d258-bd3e-47da-8b61-2bb15e43e03b')<>5
 THEN RAISE EXCEPTION 'not the isolated write database'; END IF;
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
-- Empty QA switch set. No production chat identifiers or permissions.
INSERT INTO control.switch_source(run_id,source_run,partition_key,digest)
 SELECT run_id,run_id,'runtime',encode(sha256('[]'::bytea),'hex') FROM control.partition
 WHERE run_id='e417d258-bd3e-47da-8b61-2bb15e43e03b' AND partition_key='runtime' ON CONFLICT DO NOTHING;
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
INSERT INTO identity.binding_proof VALUES('e417d258-bd3e-47da-8b61-2bb15e43e03b',44001,44001,'94000044001',
  now()+interval '2 hours',NULL) ON CONFLICT DO NOTHING;
INSERT INTO identity.binding_proof VALUES('e417d258-bd3e-47da-8b61-2bb15e43e03b',44001,44004,'94000044004',
  now()+interval '2 hours',NULL) ON CONFLICT DO NOTHING;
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
