BEGIN;
-- No application receives direct INSERT/UPDATE. Only the non-login catalog
-- owner may replace the simulation of a chart whose note count changed.
GRANT SELECT,INSERT,UPDATE(result,created_at) ON catalog.random_v2_increment TO da2_catalog_owner;
DROP POLICY IF EXISTS worker_chart ON catalog.random_v2_increment;
CREATE POLICY worker_chart ON catalog.random_v2_increment TO da2_catalog_owner
 USING (session_user='taiko_worker' AND run_id=da2_endpoint.authorized_run())
 WITH CHECK (session_user='taiko_worker' AND run_id=da2_endpoint.authorized_run());
CREATE OR REPLACE FUNCTION catalog.save_random_chart(item jsonb)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE
 rid uuid:=da2_endpoint.authorized_run();
 sid integer:=(item->>'songId')::integer;
 diff text:=item->>'difficulty';
 row_data catalog.v2_chart%ROWTYPE;
 active_song jsonb;
BEGIN
 IF session_user<>'taiko_worker' OR rid IS NULL OR rid IS DISTINCT FROM current_setting('taiko.run_id')::uuid
    OR diff NOT IN ('hard','oni','edit') OR sid IS NULL THEN
   RAISE EXCEPTION 'unauthorized simulation writer';
 END IF;
 PERFORM 1 FROM catalog.release WHERE run_id=rid FOR SHARE;
 SELECT * INTO STRICT row_data FROM catalog.v2_chart WHERE run_id=rid AND song_id=sid AND difficulty=diff;
 SELECT attributes INTO STRICT active_song FROM catalog.item WHERE run_id=rid AND name='song_data.json' AND song_id=sid::text;
 IF item->>'side' IS DISTINCT FROM 'single' OR item->>'branch' IS NULL OR item->>'branch' NOT IN ('master','unbranched')
    OR item->>'course' IS NULL OR item->>'course' NOT IN (diff,diff||'_single')
    OR item->'totalNotes' IS DISTINCT FROM to_jsonb(row_data.total_notes)
    OR active_song->'max_combo'->>(CASE diff WHEN 'hard' THEN 2 WHEN 'oni' THEN 3 ELSE 4 END)
         IS DISTINCT FROM row_data.total_notes::text
    OR EXISTS (SELECT FROM unnest(ARRAY['small','large']) m CROSS JOIN
        unnest(ARRAY['subConstant1','mainConstant','subConstant2','stamina','handspeed','burst','complex','rhythm']) f
        WHERE jsonb_typeof(item->m->f->'mean') IS DISTINCT FROM 'number')
    OR item->'original' IS DISTINCT FROM jsonb_build_object('subConstant1',row_data.sub_constant_1,
       'mainConstant',row_data.main_constant,'subConstant2',row_data.sub_constant_2,'stamina',row_data.stamina,
       'handspeed',row_data.handspeed,'burst',row_data.burst,'complex',row_data.complex,'rhythm',row_data.rhythm)
 THEN RAISE EXCEPTION 'simulation chart mismatch'; END IF;
 INSERT INTO catalog.random_v2_increment AS prior(run_id,model,song_id,difficulty,result)
 VALUES(rid,'ourtaiko-v2-62a3a597',sid,diff,item)
 ON CONFLICT(run_id,model,song_id,difficulty) DO UPDATE SET result=excluded.result,created_at=clock_timestamp()
 WHERE prior.result->'totalNotes' IS DISTINCT FROM excluded.result->'totalNotes';
 RETURN FOUND;
END
$$;
ALTER FUNCTION catalog.save_random_chart(jsonb) OWNER TO da2_catalog_owner;
REVOKE ALL ON FUNCTION catalog.save_random_chart(jsonb) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION catalog.save_random_chart(jsonb) TO da2_catalog_app;
COMMIT;
