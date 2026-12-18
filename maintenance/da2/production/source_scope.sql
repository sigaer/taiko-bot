-- A missing or invalid source never inherits a practice shard from the archive.
DO $$
DECLARE t text;
BEGIN
 IF NOT EXISTS (SELECT FROM pg_policy WHERE polname='addressable_source' AND polrelid='score.source'::regclass) THEN
    CREATE POLICY addressable_source ON score.source AS RESTRICTIVE TO da2_score_app
      USING (source_id ~ '^[A-Za-z0-9_-]{1,128}$');
 END IF;
 FOREACH t IN ARRAY ARRAY['live_watch','live_receipt','live_chart','live_shard_source']
 LOOP
   IF NOT EXISTS (SELECT FROM pg_policy WHERE polname='practice_source' AND polrelid=format('score.%I',t)::regclass) THEN
     EXECUTE format('CREATE POLICY practice_source ON score.%I AS RESTRICTIVE TO da2_score_app
        USING (EXISTS (SELECT FROM da2_slim.score_source s WHERE s.id=%I.scope_key))
        WITH CHECK (EXISTS (SELECT FROM da2_slim.score_source s WHERE s.id=%I.scope_key
          AND NOT coalesce((s.extra->>''excluded'')::boolean,false)
          AND NOT coalesce((s.extra->>''deleted'')::boolean,false)))',
        t,t,t);
   END IF;
 END LOOP;
END $$;

-- Owner-executed object reads must enforce the same run and source boundary as RLS.
GRANT USAGE ON SCHEMA da2_endpoint TO da2_score_owner;
GRANT EXECUTE ON FUNCTION da2_endpoint.authorized_run() TO da2_score_owner;
-- A session cannot choose a migration batch through a custom GUC.
CREATE OR REPLACE FUNCTION score.read_object(p_run uuid,p_key text,p_source text,p_digest text) RETURNS bytea
 LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
 SELECT original_bytes FROM score.raw_record JOIN score.partition USING (run_id,partition_key)
 JOIN score.migration_run USING(run_id)
 WHERE run_id=p_run AND p_run=current_setting('taiko.run_id')::uuid AND partition_key=p_key
   AND p_run=da2_endpoint.authorized_run() AND p_source ~ '^[A-Za-z0-9_-]{1,128}$'
   AND source_system='runtime' AND status='verified' AND source_id=p_source AND digest=p_digest
$$;
CREATE OR REPLACE FUNCTION score.object_size(p_run uuid,p_key text,p_source text,p_digest text) RETURNS bigint
 LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
 SELECT byte_size FROM score.raw_record JOIN score.partition USING (run_id,partition_key)
 JOIN score.migration_run USING(run_id)
 WHERE run_id=p_run AND p_run=current_setting('taiko.run_id')::uuid AND partition_key=p_key
   AND p_run=da2_endpoint.authorized_run() AND p_source ~ '^[A-Za-z0-9_-]{1,128}$'
   AND source_system='runtime' AND status='verified' AND source_id=p_source AND digest=p_digest
$$;
