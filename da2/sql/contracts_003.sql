-- Lock the credential, account and authorization before the source writer runs.
SET LOCAL ROLE da2_identity_owner;
CREATE FUNCTION identity.source_owner(r uuid,u numeric,session_key text,b numeric,s text,provider text)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE verified bigint;
BEGIN
 IF r IS DISTINCT FROM current_setting('taiko.run_id')::uuid OR u IS NULL OR u NOT BETWEEN 1 AND 9007199254740991
   OR s IS NULL OR s !~ '^[0-9]{1,25}$' OR provider IS NULL OR provider NOT IN ('hiroba','wahlap') THEN RETURN false; END IF;
 SELECT a.email_verified INTO verified FROM identity.web_user_accounts a JOIN identity.partition p USING(run_id,partition_key)
 WHERE a.run_id=r AND a.id=u AND p.status='verified' FOR UPDATE OF a;
 IF NOT FOUND THEN RETURN false; END IF;
 IF b IS NULL THEN RETURN session_key IS NULL AND verified=1; END IF;
 IF session_key IS NOT NULL THEN
  PERFORM 1 FROM identity.web_user_sessions t JOIN identity.partition p USING(run_id,partition_key)
   WHERE t.run_id=r AND t.user_id=u AND t.session_token=session_key AND p.status='verified'
   AND t.expires_at>(clock_timestamp() AT TIME ZONE 'Asia/Shanghai') FOR UPDATE OF t;
  IF NOT FOUND THEN RETURN false; END IF;
 END IF;
 PERFORM 1 FROM identity.web_taiko_bindings WHERE run_id=r AND user_id=u AND taiko_id=s ORDER BY id LIMIT 2 FOR UPDATE;
 RETURN (SELECT count(*) FROM identity.web_taiko_bindings WHERE run_id=r AND user_id=u AND taiko_id=s)=1
   AND EXISTS (SELECT 1 FROM identity.web_taiko_bindings t JOIN identity.partition p USING(run_id,partition_key)
    WHERE t.run_id=r AND t.user_id=u AND t.taiko_id=s AND t.id=b AND t.source=provider
    AND t.manual_account_id IS NULL AND p.status='verified')
   AND NOT EXISTS (SELECT 1 FROM identity.web_taiko_binding_revocations WHERE run_id=r AND binding_id=b);
END $$;
REVOKE ALL ON FUNCTION identity.source_owner FROM PUBLIC;
GRANT EXECUTE ON FUNCTION identity.source_owner TO da2_score_owner;
SET LOCAL ROLE da2_product_owner;
CREATE FUNCTION product.source_developer(r uuid,u numeric,credential text,token numeric,application numeric)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE approved_app numeric;
BEGIN
 SELECT t.application_id INTO approved_app FROM product.web_developer_tokens t JOIN product.partition p USING(run_id,partition_key)
 WHERE t.run_id=r AND r=current_setting('taiko.run_id')::uuid AND t.id=token AND t.user_id=u
  AND t.token_hash=credential AND t.status='active' AND t.revoked_at IS NULL AND p.status='verified' FOR UPDATE OF t;
 IF NOT FOUND THEN RETURN false; END IF;
 IF application IS NULL THEN RETURN true; END IF;
 PERFORM 1 FROM product.web_developer_applications a WHERE a.run_id=r AND a.id=approved_app AND a.id=application
   AND a.user_id=u AND a.status='approved' FOR UPDATE;
 RETURN FOUND;
END $$;
REVOKE ALL ON FUNCTION product.source_developer FROM PUBLIC;
GRANT EXECUTE ON FUNCTION product.source_developer TO da2_score_owner;
SET LOCAL ROLE da2_score_owner;
CREATE FUNCTION score.authorized_source(p_run uuid,p_user numeric,p_credential text,p_binding numeric,
 p_taiko text,p_provider text,p_token numeric,p_application numeric)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
 IF p_credential IS NULL OR p_credential !~ '^[a-f0-9]{64}$'
   OR (p_binding IS NULL)=(p_application IS NULL) OR (p_token IS NULL AND p_binding IS NULL)
 THEN RETURN false; END IF;
 IF identity.source_owner(p_run,p_user,CASE WHEN p_token IS NULL THEN p_credential END,
     p_binding,p_taiko,p_provider) IS NOT TRUE THEN RETURN false; END IF;
 IF p_token IS NULL THEN RETURN true; END IF;
 RETURN product.source_developer(p_run,p_user,p_credential,p_token,p_application);
END $$;
REVOKE ALL ON FUNCTION score.authorized_source FROM PUBLIC;
GRANT EXECUTE ON FUNCTION score.authorized_source TO da2_score_app;
SET LOCAL ROLE da2_contracts_owner;
