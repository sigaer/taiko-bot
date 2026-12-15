-- Run before deploying the selector. Existing current bindings are never changed.
BEGIN;
SET LOCAL lock_timeout='2s';
LOCK TABLE identity.web_taiko_bindings IN SHARE ROW EXCLUSIVE MODE;
DO $$
BEGIN
 IF EXISTS (SELECT FROM identity.web_taiko_bindings WHERE is_current=1
            GROUP BY run_id,user_id HAVING count(*)>1)
 THEN RAISE EXCEPTION 'multiple current bindings, resolve ownership first'; END IF;
 IF EXISTS (SELECT FROM identity.web_taiko_bindings b JOIN identity.web_taiko_binding_revocations r
            ON r.run_id=b.run_id AND r.binding_id=b.id)
 THEN RAISE EXCEPTION 'revoked binding still active'; END IF;
END $$;
WITH missing AS (
 SELECT run_id,user_id,min(id) AS id FROM identity.web_taiko_bindings
 GROUP BY run_id,user_id HAVING count(*) FILTER (WHERE is_current=1)=0
)
UPDATE identity.web_taiko_bindings b SET is_current=1,updated_at=localtimestamp
FROM missing m WHERE (b.run_id,b.user_id,b.id)=(m.run_id,m.user_id,m.id);

CREATE UNIQUE INDEX IF NOT EXISTS web_taiko_bindings_one_current
 ON identity.web_taiko_bindings(run_id,user_id) WHERE is_current=1;

-- Keep the ACL and owner of both existing authorization contracts.
CREATE OR REPLACE FUNCTION identity.lock_owned_binding(r uuid,u numeric,b numeric,required_current boolean)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
 IF r IS NULL OR r IS DISTINCT FROM current_setting('taiko.run_id',true)::uuid
    OR u IS NULL OR b IS NULL OR required_current IS NULL THEN RETURN false; END IF;
 PERFORM 1 FROM identity.web_user_accounts a JOIN identity.partition p USING(run_id,partition_key)
   WHERE a.run_id=r AND a.id=u AND p.status='verified' FOR UPDATE OF a;
 IF NOT FOUND THEN RETURN false; END IF;
 PERFORM 1 FROM identity.web_taiko_bindings t JOIN identity.partition p USING(run_id,partition_key)
   WHERE t.run_id=r AND t.user_id=u AND t.id=b AND p.status='verified'
     AND (NOT required_current OR t.is_current=1) FOR UPDATE OF t;
 RETURN FOUND AND NOT EXISTS(SELECT FROM identity.web_taiko_binding_revocations WHERE run_id=r AND binding_id=b);
END $$;

CREATE OR REPLACE FUNCTION identity.active_sync_binding(r uuid,u numeric,b numeric,s text,provider text)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
 IF provider IS NULL OR provider NOT IN ('wahlap','hiroba') OR u NOT BETWEEN 1 AND 9007199254740991
    OR s IS NULL OR s !~ '^[0-9]{1,25}$' OR NOT identity.lock_owned_binding(r,u,b,true)
 THEN RETURN false; END IF;
 RETURN EXISTS(SELECT FROM identity.web_taiko_bindings t WHERE t.run_id=r AND t.user_id=u AND t.id=b
     AND t.taiko_id=s AND t.source=provider AND t.manual_account_id IS NULL);
END $$;
COMMIT;
