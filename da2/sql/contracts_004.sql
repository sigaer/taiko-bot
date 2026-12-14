-- Lock the credential, account and authorization before the source writer runs.
SET LOCAL ROLE da2_identity_owner;
CREATE OR REPLACE FUNCTION identity.source_owner(r uuid,u numeric,session_key text,b numeric,s text,provider text)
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
  -- Serialize with IdentityRepository.revoke and the Viewer logout endpoint.
  PERFORM pg_advisory_xact_lock(hashtextextended(encode(sha256(convert_to(session_key,'UTF8')),'hex'),0));
  PERFORM 1 FROM identity.web_user_sessions t JOIN identity.partition p USING(run_id,partition_key)
   WHERE t.run_id=r AND t.user_id=u AND t.session_token=session_key AND p.status='verified'
   AND NOT EXISTS (SELECT FROM identity.session_revocation v WHERE v.run_id=r
                    AND v.session_hash=encode(sha256(convert_to(session_key,'UTF8')),'hex'))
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
SET LOCAL ROLE da2_contracts_owner;
