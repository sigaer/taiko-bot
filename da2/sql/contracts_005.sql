GRANT USAGE ON SCHEMA identity,score TO da2_product_app;
SET LOCAL ROLE da2_identity_owner;
CREATE FUNCTION identity.lock_owned_binding(r uuid,u numeric,b numeric,required_current boolean)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
 IF r IS NULL OR r IS DISTINCT FROM current_setting('taiko.run_id',true)::uuid
    OR u IS NULL OR b IS NULL OR required_current IS NULL THEN RETURN false; END IF;
 PERFORM 1 FROM identity.web_user_accounts a JOIN identity.partition p USING (run_id,partition_key)
   WHERE a.run_id=r AND a.id=u AND p.status='verified' FOR UPDATE OF a;
 IF NOT FOUND THEN RETURN false; END IF;
 PERFORM 1 FROM identity.web_taiko_bindings t JOIN identity.partition p USING(run_id,partition_key)
   WHERE t.run_id=r AND t.user_id=u AND t.id=b AND p.status='verified' FOR UPDATE OF t;
 IF NOT FOUND THEN RETURN false; END IF;
 IF required_current AND b IS DISTINCT FROM
    (SELECT id FROM identity.web_taiko_bindings WHERE run_id=r AND user_id=u ORDER BY is_current DESC,id LIMIT 1)
 THEN RETURN false; END IF;
 RETURN NOT EXISTS(SELECT FROM identity.web_taiko_binding_revocations WHERE run_id=r AND binding_id=b);
END $$;
REVOKE ALL ON FUNCTION identity.lock_owned_binding FROM PUBLIC;
GRANT EXECUTE ON FUNCTION identity.lock_owned_binding TO da2_product_app;
SET LOCAL ROLE da2_score_owner;
CREATE FUNCTION score.song_locked(r uuid,s text,n integer,l integer)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
 IF r IS NULL OR r IS DISTINCT FROM current_setting('taiko.run_id',true)::uuid OR s IS NULL OR n IS NULL OR l IS NULL
 THEN RAISE EXCEPTION 'invalid lock scope'; END IF;
 RETURN EXISTS (SELECT FROM score.web_song_locks t JOIN score.partition p USING(run_id,partition_key)
   WHERE t.run_id=r AND t.taiko_id=s AND t.song_no=n AND t.level=l AND t.is_locked=1 AND p.status='verified');
END $$;
REVOKE ALL ON FUNCTION score.song_locked FROM PUBLIC;
GRANT EXECUTE ON FUNCTION score.song_locked TO da2_product_app;
SET LOCAL ROLE da2_contracts_owner;
