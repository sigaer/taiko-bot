-- Old receipts hash the original result string, including key order.
-- New logs use canonical JSON and never need a second representation.
BEGIN;
SET LOCAL lock_timeout='1200ms';
ALTER TABLE product.web_data_sync_logs
    ADD COLUMN IF NOT EXISTS target_ids jsonb,
    ADD COLUMN IF NOT EXISTS results jsonb,
    ADD COLUMN IF NOT EXISTS signed_results text,
    ALTER COLUMN target_ids_json_document DROP NOT NULL,
    ALTER COLUMN result_json_document DROP NOT NULL;
ALTER TABLE product.web_data_sync_logs DROP CONSTRAINT IF EXISTS sync_log_arrays;
ALTER TABLE product.web_data_sync_logs ADD CONSTRAINT sync_log_arrays CHECK (
    (target_ids IS NULL AND results IS NULL AND signed_results IS NULL AND
     target_ids_json_document IS NOT NULL AND result_json_document IS NOT NULL)
 OR (jsonb_typeof(target_ids) IS NOT DISTINCT FROM 'array' AND
     jsonb_typeof(results) IS NOT DISTINCT FROM 'array' AND
     (signed_results IS NULL OR signed_results::jsonb = results) AND
     target_ids_json_document IS NULL AND result_json_document IS NULL)
);
COMMIT;
