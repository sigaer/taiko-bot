-- Original UTF-8 JSON in a typed PostgreSQL column preserves numeric spelling
-- and the archive SHA for the private transport. No runtime filesystem lookup.
BEGIN;
CREATE TABLE IF NOT EXISTS score.history_snapshot (
 run_id uuid NOT NULL, partition_key text NOT NULL, source_id text NOT NULL,
 ordinal integer NOT NULL CHECK (ordinal>0), logical_name text NOT NULL,
 sort_time timestamp NOT NULL, time_basis text NOT NULL CHECK(time_basis IN ('filename','mtime')),
 mtime_ns bigint NOT NULL, ctime_ns bigint NOT NULL, observed_at timestamp, writer_source text,
 kind text NOT NULL CHECK(kind IN ('full','implicit','delta','legacy_patch')),
 digest text NOT NULL, byte_size integer NOT NULL, payload json NOT NULL,
 PRIMARY KEY(run_id,partition_key,source_id,ordinal),
 UNIQUE(run_id,partition_key,source_id,logical_name),
 CHECK (digest=encode(sha256(convert_to(payload::text,'UTF8')),'hex')
        AND octet_length(payload::text)=byte_size AND byte_size BETWEEN 2 AND 67108864)
);
CREATE TABLE IF NOT EXISTS score.history_recovery (
 run_id uuid NOT NULL, partition_key text NOT NULL, source_id text NOT NULL,
 baseline_digest text NOT NULL, files integer NOT NULL, gaps integer NOT NULL,
 version text NOT NULL, verified_at timestamptz DEFAULT now() NOT NULL,
 PRIMARY KEY(run_id,partition_key,source_id)
);
ALTER TABLE score.history_recovery ADD COLUMN IF NOT EXISTS matches_current boolean NOT NULL DEFAULT false;
ALTER TABLE score.history_snapshot ENABLE ROW LEVEL SECURITY;
ALTER TABLE score.history_recovery ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON score.history_snapshot, score.history_recovery FROM PUBLIC;
-- A point check avoids rescanning all production sources for each chart delta.
CREATE OR REPLACE FUNCTION score.history_visible(r uuid,k text,sid text) RETURNS boolean
 LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
 SELECT r=da2_endpoint.authorized_run() AND r=current_setting('taiko.run_id')::uuid
 AND sid ~ '^[A-Za-z0-9_-]{1,128}$' AND EXISTS (
    SELECT FROM score.source s JOIN score.partition p USING(run_id,partition_key)
    WHERE (s.run_id,s.partition_key,s.source_id)=(r,k,sid) AND s.current_present AND p.status='verified')
$$;
REVOKE ALL ON FUNCTION score.history_visible(uuid,text,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION score.history_visible(uuid,text,text) TO da2_score_app;
DROP POLICY IF EXISTS recovered_read ON score.history_recovery;
CREATE POLICY recovered_read ON score.history_recovery FOR SELECT TO da2_score_app
 USING (score.history_visible(run_id,partition_key,source_id));
DROP POLICY IF EXISTS history_read ON score.history_snapshot;
CREATE POLICY history_read ON score.history_snapshot FOR SELECT TO da2_score_app
 USING (EXISTS (SELECT FROM score.history_recovery r WHERE (r.run_id,r.partition_key,r.source_id)=
 (history_snapshot.run_id,history_snapshot.partition_key,history_snapshot.source_id)
 AND greatest(sort_time,observed_at) <= (r.verified_at AT TIME ZONE 'Asia/Shanghai') + interval '5 minutes'));
GRANT SELECT ON score.history_snapshot,score.history_recovery TO da2_score_app;
-- The score seal still forbids writes to current and history. Only the
-- independent daily calculation may persist under a shared source lease.
CREATE OR REPLACE FUNCTION score.daily_allowed(r uuid,k text,sid text) RETURNS boolean
 LANGUAGE sql STABLE SECURITY INVOKER SET search_path=pg_catalog AS $$
 SELECT score.unsealed(r,k) OR (session_user='taiko_bot' AND EXISTS (
   SELECT FROM score.history_recovery h JOIN score.current_seal c USING(run_id,partition_key,source_id)
   WHERE (h.run_id,h.partition_key,h.source_id)=(r,k,sid) AND h.baseline_digest=c.digest))
$$;
REVOKE ALL ON FUNCTION score.daily_allowed(uuid,text,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION score.daily_allowed(uuid,text,text) TO da2_score_app;
ALTER POLICY block_sealed_insert ON score.daily_measurement
 WITH CHECK (score.daily_allowed(run_id,partition_key,source_id));
ALTER POLICY block_sealed_update ON score.daily_measurement
 USING (score.daily_allowed(run_id,partition_key,source_id))
 WITH CHECK (score.daily_allowed(run_id,partition_key,source_id));
COMMIT;
