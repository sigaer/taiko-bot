CREATE FUNCTION score.object_size(p_run uuid,p_key text,p_source text,p_digest text) RETURNS bigint
 LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
 SELECT byte_size FROM score.raw_record JOIN score.partition USING (run_id,partition_key)
 WHERE run_id=p_run AND p_run=current_setting('taiko.run_id')::uuid AND partition_key=p_key
   AND status='verified' AND source_id=p_source AND digest=p_digest
$$;
REVOKE ALL ON FUNCTION score.object_size(uuid,text,text,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION score.object_size(uuid,text,text,text) TO da2_score_app;
