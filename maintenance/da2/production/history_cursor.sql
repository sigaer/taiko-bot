-- Optional cursor continuity. Raw receipts and score events remain immutable.
BEGIN;
ALTER TABLE score.history_recovery ADD COLUMN IF NOT EXISTS prior_sequence bigint,
 ADD COLUMN IF NOT EXISTS prior_version text, ADD COLUMN IF NOT EXISTS prior_parent text;
-- A resumed PG writer starts at local sequence zero. Anchor its numbers
-- after the last verified pre-cutover position for business consumers.
CREATE OR REPLACE VIEW score.business_revision WITH (security_invoker=true) AS
 SELECT c.run_id,c.partition_key,c.source_id,c.commit_id,
   c.sequence+CASE WHEN r.version IS NULL THEN 0 ELSE coalesce(r.prior_sequence,0)+1 END AS sequence,
   CASE WHEN c.sequence=0 AND c.parent_id IS NULL THEN coalesce(r.prior_version,left(r.version,32))
        ELSE c.parent_id END AS parent_id,c.request_digest,c.dependency_digest
 FROM score.commit_record c LEFT JOIN score.native_origin n USING(run_id,partition_key,source_id)
 LEFT JOIN score.history_recovery r ON (r.run_id,r.partition_key,r.source_id,r.baseline_digest)=
   (n.run_id,n.partition_key,n.source_id,n.baseline_digest);
CREATE OR REPLACE VIEW score.business_head WITH (security_invoker=true) AS
 SELECT r.* FROM score.head h JOIN score.business_revision r USING(run_id,partition_key,source_id,commit_id);
GRANT SELECT ON score.business_revision, score.business_head TO da2_score_app;
-- Enrollment can watch a recovered baseline without giving writers access to
-- the sealed current score or issuing retroactive rewards.
ALTER POLICY practice_source ON score.live_watch WITH CHECK (
 EXISTS (SELECT FROM score.source s WHERE s.run_id=live_watch.run_id AND s.source_id=live_watch.scope_key
 AND (s.kind='managed' OR (session_user='taiko_bot' AND EXISTS (
  SELECT FROM score.history_recovery h WHERE h.run_id=s.run_id AND h.source_id=s.source_id)))));
COMMIT;
