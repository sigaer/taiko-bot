-- Commit the authenticated result with the score. Viewer can rebuild the
-- human-facing log after a lost connection without acquiring the score again.
BEGIN;
CREATE SEQUENCE IF NOT EXISTS product.sync_log_seq;
ALTER SEQUENCE product.sync_log_seq OWNER TO da2_product_owner;
LOCK TABLE product.web_data_sync_logs IN SHARE ROW EXCLUSIVE MODE;
SELECT setval('product.sync_log_seq',greatest((SELECT last_value+1 FROM product.sync_log_seq),
 (SELECT coalesce(max(id),0)+1 FROM product.web_data_sync_logs))::bigint,false);
GRANT USAGE ON SEQUENCE product.sync_log_seq TO da2_product_app;
ALTER TABLE product.web_data_sync_receipts ADD COLUMN IF NOT EXISTS outcome jsonb;
GRANT SELECT(outcome) ON product.web_data_sync_receipts TO da2_product_app;
GRANT USAGE ON SCHEMA product TO da2_score_app;
GRANT USAGE ON SCHEMA da2_endpoint TO da2_product_owner;
GRANT EXECUTE ON FUNCTION da2_endpoint.authorized_run() TO da2_product_owner;
CREATE OR REPLACE FUNCTION product.commit_sync(request text,digest text,u numeric,s text,result jsonb)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE r uuid:=da2_endpoint.authorized_run(); receipt jsonb;
BEGIN
 IF session_user<>'taiko_sync' OR r IS NULL OR NOT product.pending_sync(r,request,digest,u,s)
  OR coalesce(result->>'status','') NOT IN ('failed','partial','success')
  OR jsonb_typeof((result->>'resultsJson')::jsonb) IS DISTINCT FROM 'array'
  OR jsonb_typeof((result->>'targetIdsJson')::jsonb) IS DISTINCT FROM 'array'
  THEN RAISE EXCEPTION 'invalid sync request'; END IF;
 receipt:=result||jsonb_build_object('logId',nextval('product.sync_log_seq'),'completedAt',clock_timestamp());
 UPDATE product.web_data_sync_receipts SET outcome=receipt WHERE run_id=r AND request_id=request
  AND request_hash=digest AND user_id=u AND taiko_id=s AND log_id IS NULL AND outcome IS NULL;
 IF NOT FOUND THEN RAISE EXCEPTION 'request already processed'; END IF;
 RETURN receipt;
END $$;
ALTER FUNCTION product.commit_sync(text,text,numeric,text,jsonb) OWNER TO da2_product_owner;
REVOKE ALL ON FUNCTION product.commit_sync(text,text,numeric,text,jsonb) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION product.commit_sync(text,text,numeric,text,jsonb) TO da2_score_app;
-- The login still cannot inherit the Catalog role. Score decoding needs its
-- existing alias and difficulty reads for B20 measurements.
GRANT da2_catalog_app TO taiko_sync WITH INHERIT FALSE,SET TRUE;
CREATE OR REPLACE FUNCTION product.release_unsent(request text,digest text,u numeric,s text)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE r uuid:=da2_endpoint.authorized_run();
BEGIN
 IF session_user<>'taiko_viewer' OR r IS NULL OR r IS DISTINCT FROM current_setting('taiko.run_id')::uuid
 THEN RAISE EXCEPTION 'invalid scope'; END IF;
 DELETE FROM product.web_data_sync_receipts WHERE run_id=r AND request_id=request AND request_hash=digest
  AND partition_key='runtime' AND user_id=u AND taiko_id=s AND log_id IS NULL AND outcome IS NULL;
END $$;
ALTER FUNCTION product.release_unsent(text,text,numeric,text) OWNER TO da2_product_owner;
REVOKE ALL ON FUNCTION product.release_unsent(text,text,numeric,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION product.release_unsent(text,text,numeric,text) TO da2_product_app;
COMMIT;
