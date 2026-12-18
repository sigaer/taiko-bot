-- Keep the recommendation daily archives usable after score_source replaces
-- the old run-scoped source registry.  The archive keeps its historical
-- run_id/partition_key columns, but its writer no longer needs an old
-- score.source row, an old current_seal or a per-source score partition.
BEGIN;

ALTER TABLE score.daily_measurement
    DROP CONSTRAINT IF EXISTS daily_measurement_run_id_partition_key_source_id_fkey;
ALTER TABLE score.daily_measurement
    DROP CONSTRAINT IF EXISTS daily_measurement_source_fkey;
ALTER TABLE score.daily_measurement
    ADD CONSTRAINT daily_measurement_source_fkey
    FOREIGN KEY (source_id) REFERENCES da2_slim.score_source(id) ON DELETE CASCADE;

DROP POLICY IF EXISTS block_sealed_insert ON score.daily_measurement;
DROP POLICY IF EXISTS block_sealed_update ON score.daily_measurement;
DROP POLICY IF EXISTS runtime ON score.daily_measurement;
CREATE POLICY runtime ON score.daily_measurement TO da2_score_app
    USING (run_id=current_setting('taiko.run_id')::uuid)
    WITH CHECK (run_id=current_setting('taiko.run_id')::uuid);

COMMIT;
