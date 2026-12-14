-- Administered once after domain migrations, using read-only authorization contracts.
GRANT USAGE ON SCHEMA principal TO da2_score_app;
GRANT SELECT ON principal.bindings,principal.binding_states TO da2_score_app;
GRANT USAGE ON SCHEMA identity,product TO da2_score_owner;
SET LOCAL ROLE da2_identity_owner;
CREATE FUNCTION identity.active_sync_binding(r uuid,u numeric,b numeric,s text,provider text)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE binding record;
BEGIN
 IF r IS DISTINCT FROM current_setting('taiko.run_id')::uuid OR provider NOT IN ('wahlap','hiroba')
    OR u NOT BETWEEN 1 AND 9007199254740991 OR s !~ '^[0-9]{1,25}$' THEN RETURN false; END IF;
 PERFORM 1 FROM identity.web_user_accounts a JOIN identity.partition p USING(run_id,partition_key)
 WHERE a.run_id=r AND a.id=u AND p.status='verified' FOR UPDATE OF a;
 IF NOT FOUND THEN RETURN false; END IF;
 PERFORM 1 FROM identity.web_taiko_bindings t WHERE t.run_id=r AND t.user_id=u ORDER BY id LIMIT 129 FOR UPDATE;
 IF (SELECT count(*) FROM identity.web_taiko_bindings WHERE run_id=r AND user_id=u)>128 THEN RETURN false; END IF;
 SELECT t.*,p.status INTO binding FROM identity.web_taiko_bindings t JOIN identity.partition p USING(run_id,partition_key)
 WHERE t.run_id=r AND t.user_id=u ORDER BY is_current DESC,id LIMIT 1;
 RETURN FOUND AND binding.status='verified' AND binding.id=b AND binding.taiko_id=s AND binding.source=provider
    AND binding.manual_account_id IS NULL AND NOT EXISTS (
      SELECT 1 FROM identity.web_taiko_binding_revocations WHERE run_id=r AND binding_id=b);
END $$;
REVOKE ALL ON FUNCTION identity.active_sync_binding FROM PUBLIC;
GRANT EXECUTE ON FUNCTION identity.active_sync_binding TO da2_score_owner;
SET LOCAL ROLE da2_product_owner;
CREATE FUNCTION product.pending_sync(r uuid,request text,digest text,u numeric,s text) RETURNS boolean
 LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
 PERFORM 1 FROM product.web_data_sync_receipts t JOIN product.partition p USING(run_id,partition_key)
 WHERE t.run_id=r AND r=current_setting('taiko.run_id')::uuid AND t.request_id=request
   AND t.request_hash=digest AND t.user_id=u AND t.taiko_id=s AND p.status='verified'
   AND t.log_id IS NULL AND t.log_hash IS NULL FOR UPDATE OF t;
 RETURN FOUND;
END $$;
REVOKE ALL ON FUNCTION product.pending_sync FROM PUBLIC;
GRANT EXECUTE ON FUNCTION product.pending_sync TO da2_score_owner;
SET LOCAL ROLE da2_score_owner;
CREATE FUNCTION score.authorized_sync(p_run uuid,p_request text,p_digest text,p_user numeric,
 p_binding numeric,p_taiko text,p_source text) RETURNS boolean
 LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
 IF identity.active_sync_binding(p_run,p_user,p_binding,p_taiko,p_source) IS NOT TRUE THEN
    RETURN false;
 END IF;
 RETURN product.pending_sync(p_run,p_request,p_digest,p_user,p_taiko);
END $$;
REVOKE ALL ON FUNCTION score.authorized_sync FROM PUBLIC;
GRANT EXECUTE ON FUNCTION score.authorized_sync TO da2_score_app;
SET LOCAL ROLE da2_contracts_owner;
