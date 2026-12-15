-- Viewer -> native Bot requests carry only hashes. Prove the current grant
-- under the operation's own PG locks, including every returned service source.
BEGIN;
GRANT USAGE ON SCHEMA product TO da2_identity_owner;
GRANT USAGE ON SCHEMA identity TO da2_score_app,da2_score_owner,da2_principal_owner;
GRANT USAGE ON SCHEMA da2_endpoint TO da2_product_owner;
GRANT EXECUTE ON FUNCTION da2_endpoint.authorized_run() TO da2_product_owner;
CREATE OR REPLACE FUNCTION product.bot_proxy_token(u numeric,t numeric,h text)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE r uuid:=da2_endpoint.authorized_run(); app numeric;
BEGIN
 IF session_user<>'taiko_bot' OR r IS NULL OR r IS DISTINCT FROM current_setting('taiko.run_id')::uuid
  OR coalesce(h,'') !~ '^[0-9a-f]{64}$' THEN RETURN NULL; END IF;
 SELECT application_id INTO app FROM product.web_developer_tokens WHERE run_id=r AND user_id=u
  AND id=t AND token_hash=h AND status='active' AND revoked_at IS NULL FOR SHARE;
 IF NOT FOUND THEN RETURN NULL; END IF;
 PERFORM 1 FROM product.web_developer_applications WHERE run_id=r AND user_id=u AND id=app AND status='approved' FOR SHARE;
 RETURN CASE WHEN FOUND THEN 'approved/'||app::text ELSE 'active' END;
END $$;
ALTER FUNCTION product.bot_proxy_token(numeric,numeric,text) OWNER TO da2_product_owner;
REVOKE ALL ON FUNCTION product.bot_proxy_token(numeric,numeric,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION product.bot_proxy_token(numeric,numeric,text) TO da2_identity_owner;

CREATE OR REPLACE FUNCTION identity.bot_proxy_authorize(a jsonb,sc text,p text,s text,provider text)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE r uuid:=da2_endpoint.authorized_run(); u numeric:=(a->>'userId')::numeric;
 t numeric:=(a->>'tokenId')::numeric; h text:=a->>'session'; dev text; verified integer;
 g identity.taiko_source_service_grants%ROWTYPE; q text; owner_id numeric;
BEGIN
 IF session_user<>'taiko_bot' OR r IS NULL OR r IS DISTINCT FROM current_setting('taiko.run_id')::uuid
 OR u IS NULL OR u<=0 OR sc IS NULL OR sc NOT IN ('bind_read','bind_write','bind_current','bind_visibility','bind_remove',
 'bind_migrate','score_token_issue','hiroba_bind','hiroba_credential_status','wahlap_update','hiroba_sync')
 OR (p IS NOT NULL AND p !~ '^([0-9]{1,128}|onebot_v11:[0-9]{1,128}|qq_official:[A-Za-z0-9_-]{1,128})$')
 OR (p IS NULL AND sc NOT IN ('hiroba_bind','hiroba_credential_status','wahlap_update','hiroba_sync'))
 OR (s IS NOT NULL AND s !~ '^[0-9]{1,25}$')
 OR (sc IN ('hiroba_credential_status','wahlap_update','hiroba_sync') AND s IS NULL)
 THEN RETURN NULL; END IF;
 SELECT email_verified INTO verified FROM identity.web_user_accounts WHERE run_id=r AND id=u FOR SHARE;
 IF NOT FOUND THEN RETURN NULL; END IF;
 IF t IS NULL THEN
  IF coalesce(h,'') !~ '^[0-9a-f]{64}$' THEN RETURN NULL; END IF;
  PERFORM pg_advisory_xact_lock(hashtextextended(h,0));
  IF NOT EXISTS(SELECT FROM identity.live_session WHERE run_id=r AND user_id=u AND session_hash=h) THEN RETURN NULL; END IF;
 ELSE
  dev:=product.bot_proxy_token(u,t,a->>'tokenHash');
  IF dev IS NULL THEN RETURN NULL; END IF;
  -- Private jobs may pin an already verified grant. The live credential
  -- and current ownership are still checked under the same locks.
  IF dev LIKE 'approved/%' AND verified=1 AND NOT (a ?| ARRAY['bindingId','qqBindingId','serviceRevision']) THEN
   IF a ? 'applicationId' AND dev IS DISTINCT FROM 'approved/'||(a->>'applicationId') THEN RETURN NULL; END IF;
   RETURN 'developer';
  END IF;
  SELECT * INTO g FROM identity.taiko_source_service_grants WHERE run_id=r AND developer_token_id=t
    AND developer_user_id=u AND status='active' AND (expires_at IS NULL OR expires_at>clock_timestamp() AT TIME ZONE 'Asia/Shanghai') FOR SHARE;
  IF FOUND AND NOT (a ?| ARRAY['bindingId','qqBindingId','applicationId'])
    AND (NOT a ? 'serviceRevision' OR g.revision_nonce=a->>'serviceRevision')
    AND g.service_name ~ '^[A-Za-z0-9_-]{1,64}$' AND g.revision_nonce ~ '^[a-f0-9]{32}$'
    AND EXISTS(SELECT FROM identity.document_node n WHERE n.run_id=r AND n.partition_key=g.partition_key
      AND n.document_id=g.scopes_json_document AND n.path ~ '^/[0-9]+$' AND n.string_value=sc)
    AND (sc<>'hiroba_bind' OR g.principals_json_document IS NOT NULL)
    AND (p IS NULL OR EXISTS(SELECT FROM identity.document_node n WHERE n.run_id=r AND n.partition_key=g.partition_key
      AND n.document_id=g.principals_json_document AND ((n.path='' AND n.string_value='*') OR (n.path ~ '^/[0-9]+$' AND n.string_value=p))))
    AND (s IS NULL OR EXISTS(SELECT FROM identity.document_node n WHERE n.run_id=r AND n.partition_key=g.partition_key
      AND n.document_id=g.sources_json_document AND ((n.path='' AND n.string_value='*') OR (n.path ~ '^/[0-9]+$' AND n.string_value=s))))
    THEN RETURN 'service/'||g.revision_nonce; END IF;
 END IF;
 IF a ?| ARRAY['serviceRevision','applicationId'] THEN RETURN NULL; END IF;
 IF p IS NOT NULL THEN
  q:=regexp_replace(p,'^onebot_v11:','');
  IF q !~ '^[1-9][0-9]{4,14}$' THEN RETURN NULL; END IF;
  PERFORM 1 FROM identity.web_user_qq_bindings WHERE run_id=r AND user_id=u AND qq_number=q
      AND (NOT a ? 'qqBindingId' OR id::text=a->>'qqBindingId')
      AND status='active' AND verified_at IS NOT NULL FOR SHARE;
  IF NOT FOUND THEN RETURN NULL; END IF;
 END IF;
 IF sc IN ('hiroba_bind','hiroba_credential_status','wahlap_update','hiroba_sync')
    OR (provider IS NOT NULL AND sc IN ('bind_write','score_token_issue')) THEN
  SELECT b.id INTO owner_id FROM identity.web_taiko_bindings b
   WHERE b.run_id=r AND b.user_id=u AND (s IS NULL OR b.taiko_id=s)
    AND b.source IN ('wahlap','hiroba') AND b.manual_account_id IS NULL
    AND (NOT a ? 'bindingId' OR b.id::text=a->>'bindingId')
    AND (provider IS NULL OR b.source=provider)
    AND NOT EXISTS(SELECT FROM identity.web_taiko_binding_revocations v WHERE v.run_id=r AND v.binding_id=b.id)
   ORDER BY b.id LIMIT 1 FOR SHARE;
  IF NOT FOUND THEN RETURN NULL; END IF;
 END IF;
 RETURN 'owner';
END $$;
ALTER FUNCTION identity.bot_proxy_authorize(jsonb,text,text,text,text) OWNER TO da2_identity_owner;
REVOKE ALL ON FUNCTION identity.bot_proxy_authorize(jsonb,text,text,text,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION identity.bot_proxy_authorize(jsonb,text,text,text,text)
 TO da2_principal_app,da2_score_app,da2_principal_owner,da2_score_owner;
CREATE TABLE IF NOT EXISTS principal.bot_proxy_receipt(
 run_id uuid NOT NULL, request_id text NOT NULL, principal text NOT NULL, operation text NOT NULL,
 actor_id numeric NOT NULL, intent text NOT NULL, result jsonb NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY(run_id,request_id)
);
ALTER TABLE principal.bot_proxy_receipt OWNER TO da2_principal_owner;
ALTER TABLE principal.bot_proxy_receipt ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS proxy_bot ON principal.bot_proxy_receipt;
CREATE POLICY proxy_bot ON principal.bot_proxy_receipt TO da2_principal_app
 USING(session_user='taiko_bot' AND run_id=da2_endpoint.authorized_run() AND run_id=current_setting('taiko.run_id')::uuid);
GRANT SELECT,INSERT ON principal.bot_proxy_receipt TO da2_principal_app;

CREATE OR REPLACE FUNCTION principal.proxy_credential(a jsonb,sc text,p text,s text)
RETURNS TABLE(ref text,blob bytea)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
 IF sc NOT IN ('hiroba_sync','hiroba_credential_status') OR
    identity.bot_proxy_authorize(a,sc,NULL,s,CASE WHEN sc='hiroba_sync' THEN 'hiroba' END) IS NULL
 THEN RAISE EXCEPTION 'inactive credential grant'; END IF;
 RETURN QUERY SELECT c.secret_ref,e.ciphertext FROM principal.web_hiroba_credentials c
   JOIN principal.hiroba_envelope e USING(run_id,secret_ref)
   WHERE c.run_id=da2_endpoint.authorized_run() AND c.taiko_no=s;
END $$;
ALTER FUNCTION principal.proxy_credential(jsonb,text,text,text) OWNER TO da2_principal_owner;
REVOKE ALL ON FUNCTION principal.proxy_credential(jsonb,text,text,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION principal.proxy_credential(jsonb,text,text,text) TO da2_principal_app;

CREATE OR REPLACE FUNCTION principal.proxy_store(a jsonb,p text,s text,ref text,blob bytea)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE r uuid:=da2_endpoint.authorized_run();
BEGIN
 IF s IS NULL OR s ~ '^98[0-9]{16}$' OR coalesce(ref,'') !~ '^da2-hiroba-[0-9a-f]{64}$'
    OR identity.bot_proxy_authorize(a,'hiroba_bind',p,s,'hiroba') IS NULL
    OR (p IS NOT NULL AND NOT EXISTS(SELECT FROM principal.bind WHERE run_id=r AND qq=p AND id=s AND source='hiroba'))
 THEN RAISE EXCEPTION 'inactive credential grant'; END IF;
 INSERT INTO principal.hiroba_envelope(run_id,partition_key,secret_ref,ciphertext) VALUES(r,'runtime',ref,blob);
 INSERT INTO principal.web_hiroba_credentials(run_id,taiko_no,configured_by_qq,secret_ref)
 VALUES(r,s,p,ref) ON CONFLICT(run_id,taiko_no) DO UPDATE SET
   configured_by_qq=excluded.configured_by_qq,secret_ref=excluded.secret_ref;
END $$;
ALTER FUNCTION principal.proxy_store(jsonb,text,text,text,bytea) OWNER TO da2_principal_owner;
REVOKE ALL ON FUNCTION principal.proxy_store(jsonb,text,text,text,bytea) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION principal.proxy_store(jsonb,text,text,text,bytea) TO da2_principal_app;

CREATE OR REPLACE FUNCTION score.admit_proxy(a jsonb,provider text,s text)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE r uuid:=da2_endpoint.authorized_run(); k text:='score/'||encode(sha256(convert_to(s,'UTF8')),'hex');
 typ text; baseline text; sc text:=CASE provider WHEN 'wahlap' THEN 'wahlap_update' WHEN 'hiroba' THEN 'hiroba_sync' END;
BEGIN
 IF sc IS NULL OR s IS NULL OR s ~ '^98[0-9]{16}$' OR identity.bot_proxy_authorize(a,sc,NULL,s,provider) IS NULL
 OR EXISTS(SELECT FROM score.taiko_source_lifecycle WHERE run_id=r AND taiko_id=s)
 THEN RAISE EXCEPTION 'inactive grant'; END IF;
 PERFORM pg_advisory_xact_lock(hashtextextended('score/'||r||'/'||s,0));
 SELECT kind INTO typ FROM score.source WHERE run_id=r AND partition_key=k AND source_id=s;
 IF typ='managed' THEN RETURN typ; END IF;
 IF typ='current_only' THEN
   SELECT c.digest INTO baseline FROM score.current_seal c JOIN score.observation o
     USING(run_id,partition_key,source_id,revision,digest)
     JOIN score.raw_record a USING(run_id,partition_key,source_id,digest)
    WHERE c.run_id=r AND c.partition_key=k AND c.source_id=s AND o.ordinal=0 AND o.logical_name='current'
      AND coalesce(o.source_account,s)=s AND convert_from(a.original_bytes,'UTF8')::jsonb #>> '{profile,userid}'=s;
   IF baseline IS NULL THEN RAISE EXCEPTION 'unverified baseline'; END IF;
 ELSIF typ IS NOT NULL OR EXISTS(SELECT FROM score.source WHERE source_id=s)
    OR EXISTS(SELECT FROM score.deleted_bundle WHERE source_id=s) THEN RAISE EXCEPTION 'excluded source';
 END IF;
 INSERT INTO score.native_origin(run_id,partition_key,source_id,baseline_digest) VALUES(r,k,s,baseline);
 IF typ='current_only' THEN
   UPDATE score.source SET kind='managed' WHERE run_id=r AND partition_key=k AND source_id=s;
 END IF;
 RETURN coalesce(typ,'new');
END $$;
ALTER FUNCTION score.admit_proxy(jsonb,text,text) OWNER TO da2_score_owner;
REVOKE ALL ON FUNCTION score.admit_proxy(jsonb,text,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION score.admit_proxy(jsonb,text,text) TO da2_score_app;
COMMIT;
