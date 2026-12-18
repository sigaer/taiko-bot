-- Aggregate-only checks before any viewer runtime run exists.
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
DO $$
BEGIN
 IF current_database()<>'taiko_da2' OR current_setting('cluster_name')<>'taiko-da2'
    OR current_setting('data_directory')<>'/data/disk/taiko-da2/main'
    OR session_user<>'taiko_db_admin' OR inet_server_addr() IS NOT NULL
    OR EXISTS(SELECT FROM pg_roles WHERE rolcanlogin AND rolname<>'taiko_db_admin')
    OR EXISTS(SELECT FROM identity.migration_run WHERE source_system='runtime') THEN
    RAISE EXCEPTION 'invalid migration target';
 END IF;
END $$;
SELECT 'account_orphan',count(*) FROM identity.web_taiko_bindings b
 WHERE NOT EXISTS (SELECT FROM identity.web_user_accounts a WHERE a.run_id=b.run_id AND a.id=b.user_id)
UNION ALL SELECT 'multiple_current',count(*) FROM
 (SELECT run_id,user_id FROM identity.web_taiko_bindings GROUP BY run_id,user_id
    HAVING count(*) FILTER (WHERE is_current=1)>1) u
UNION ALL SELECT 'missing_current',count(*) FROM
 (SELECT run_id,user_id FROM identity.web_taiko_bindings GROUP BY run_id,user_id
    HAVING count(*) FILTER (WHERE is_current=1)=0) u
UNION ALL SELECT 'legacy_wahlap',count(*) FROM identity.web_taiko_bindings
 WHERE source='wahlap' AND taiko_id !~ '^[0-9]{1,25}$'
UNION ALL SELECT 'missing_manual',count(*) FROM identity.web_taiko_bindings b
 WHERE source='manual' AND NOT EXISTS(SELECT FROM identity.taiko_manual_accounts m
 WHERE m.run_id=b.run_id AND m.taiko_id=b.manual_account_id)
UNION ALL SELECT 'receipt_mismatch',count(*) FROM product.web_data_sync_receipts r
 WHERE NOT EXISTS(SELECT FROM product.web_data_sync_logs l WHERE
 (l.run_id,l.id,l.user_id,l.taiko_id)=(r.run_id,r.log_id,r.user_id,r.taiko_id))
UNION ALL SELECT 'missing_ticket',count(*) FROM community.web_support_ticket_messages m
 WHERE NOT EXISTS(SELECT FROM community.web_support_tickets t WHERE t.id=m.ticket_id)
UNION ALL SELECT 'missing_thread',count(*) FROM community.forum_posts p
 WHERE NOT EXISTS(SELECT FROM community.forum_threads t WHERE t.run_id=p.run_id AND t.id=p.thread_id)
UNION ALL SELECT 'unresolved_binding_history',count(*) FROM product.web_player_goals g
 WHERE NOT EXISTS(SELECT FROM identity.web_taiko_bindings b WHERE b.id=g.binding_id AND b.user_id=g.user_id)
UNION ALL SELECT 'missing_credential_envelope',count(*) FROM principal.web_hiroba_credentials c
 WHERE NOT EXISTS(SELECT FROM principal.hiroba_envelope e WHERE e.run_id=c.run_id AND e.secret_ref=c.secret_ref)
UNION ALL SELECT 'app_can_read_envelope',has_table_privilege('da2_principal_app','principal.hiroba_envelope','SELECT')::int
UNION ALL SELECT 'app_can_read_reference',has_column_privilege('da2_principal_app','principal.web_hiroba_credentials','secret_ref','SELECT')::int
UNION ALL SELECT 'unvalidated_constraints',count(*) FROM pg_constraint WHERE NOT convalidated;
ROLLBACK;
