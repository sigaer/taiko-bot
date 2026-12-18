GRANT SELECT ON score.migration_run TO da2_score_app;
GRANT SELECT,INSERT ON score.partition, score.source,score.material,score.commit_record,
 score.head, score.observation,score.chart_score,score.field_value,score.merge_input,
 score.tombstone,score.source_gap TO da2_score_app;
GRANT UPDATE ON score.head,score.source TO da2_score_app;
GRANT INSERT ON score.raw_record TO da2_score_app;
GRANT SELECT,INSERT,UPDATE,DELETE ON score.public_score_tokens,score.web_song_locks TO da2_score_app;
CREATE SEQUENCE score.public_token_id_seq;
CREATE SEQUENCE score.song_lock_id_seq;
GRANT USAGE ON SEQUENCE score.public_token_id_seq,score.song_lock_id_seq TO da2_score_app;
ALTER TABLE score.partition ENABLE ROW LEVEL SECURITY;
CREATE POLICY loader ON score.partition TO da2_score_loader USING (true);
CREATE POLICY runtime ON score.partition TO da2_score_app
 USING (run_id=current_setting('taiko.run_id')::uuid AND status='verified');
DO $$
DECLARE t text;
BEGIN
 FOREACH t IN ARRAY ARRAY['source','raw_record','material','commit_record','head','observation',
 'chart_score','field_value','merge_input','tombstone','source_gap','public_score_tokens','web_song_locks']
 LOOP
   EXECUTE format('ALTER TABLE score.%I ENABLE ROW LEVEL SECURITY',t);
   EXECUTE format('CREATE POLICY loader ON score.%I TO da2_score_loader USING (true)',t);
   EXECUTE format('CREATE POLICY runtime ON score.%I TO da2_score_app USING
      (run_id=current_setting(''taiko.run_id'')::uuid AND partition_key IN
       (SELECT p.partition_key FROM score.partition p WHERE p.run_id=current_setting(''taiko.run_id'')::uuid AND p.status=''verified''))',t);
 END LOOP;
END $$;
CREATE FUNCTION score.read_object(p_run uuid,p_key text,p_source text,p_digest text) RETURNS bytea
 LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
 SELECT original_bytes FROM score.raw_record JOIN score.partition USING (run_id,partition_key)
 WHERE run_id=p_run AND p_run=current_setting('taiko.run_id')::uuid AND partition_key=p_key
   AND status='verified' AND source_id=p_source AND digest=p_digest
$$;
REVOKE ALL ON FUNCTION score.read_object(uuid,text,text,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION score.read_object(uuid,text,text,text) TO da2_score_app;
