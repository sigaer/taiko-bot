BEGIN;
CREATE OR REPLACE FUNCTION catalog.refresh_growth_model() RETURNS void
 LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog AS $$
DECLARE r uuid:=da2_endpoint.authorized_run(); doc bytea; data bytea; label text;
BEGIN
 IF session_user NOT IN ('taiko_viewer','taiko_bot','taiko_worker') OR r IS NULL THEN RAISE EXCEPTION 'invalid catalog writer'; END IF;
 SELECT convert_to('taiko-growth-revision-v2','UTF8')||decode('00','hex')||
   convert_to(artifact_identity,'UTF8')||decode('00','hex') INTO STRICT data
   FROM catalog.growth_model WHERE run_id=r FOR UPDATE;
 FOREACH label IN ARRAY ARRAY['rating_structured_with_ids.json','song_data.json','song_alias.json'] LOOP
   SELECT original_bytes INTO STRICT doc FROM catalog.dataset WHERE run_id=r AND name=label;
   data:=data||convert_to('songs/'||label,'UTF8')||decode('00','hex')||doc;
 END LOOP;
 UPDATE catalog.growth_model SET model_revision=encode(sha256(data),'hex') WHERE run_id=r;
END
$$;
ALTER FUNCTION catalog.refresh_growth_model() OWNER TO da2_catalog_owner;
REVOKE ALL ON FUNCTION catalog.refresh_growth_model() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION catalog.refresh_growth_model() TO da2_admin_app,da2_catalog_owner;

-- Only the scheduled catalog publisher may replace a batch. Check the release
-- under the same lock as the Viewer before touching any previously read rows.
GRANT INSERT ON catalog.song_history TO da2_catalog_owner;
CREATE OR REPLACE FUNCTION catalog.publish_daily(parent text, names text[], bodies bytea[], v2 jsonb)
 RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE
 rid uuid:=da2_endpoint.authorized_run();
 prev catalog.release%ROWTYPE;
 doc jsonb;
 label text;
 prev_model text;
 prior_ids text[];
 song_ids text[];
 next_rev text;
 row_total integer;
BEGIN
 IF session_user<>'taiko_worker' OR rid IS NULL OR rid IS DISTINCT FROM current_setting('taiko.run_id')::uuid
    OR cardinality(names) IS DISTINCT FROM cardinality(bodies)
    OR cardinality(names) IS DISTINCT FROM (SELECT count(DISTINCT n)::integer FROM unnest(names) n)
    OR cardinality(names)=0
    OR NOT names <@ ARRAY['song_data.json','song_data_raw.json','cn_song_positions.json',
               'title_catalog_cache.json','title_song_relations.json','rating_structured_with_ids.json',
               'constants_id_v2.csv','song_score.json','taiko_goku_onis.json','catalog_constants.json',
               'song_id2tjapath.json','ourtaiko_charts.json','taiko_song_database.json',
               'analyze_result_filtered.json','branch_audio_manifest.json']
    OR ('song_data.json'=ANY(names))<>('song_data_raw.json'=ANY(names)) THEN
   RAISE EXCEPTION 'invalid daily catalog publication';
 END IF;
 IF 'title_catalog_cache.json'=ANY(names) THEN
   PERFORM pg_advisory_xact_lock(hashtextextended('titles/'||rid, 0));
 END IF;
 SELECT * INTO STRICT prev FROM catalog.release WHERE run_id=rid FOR UPDATE;
 IF prev.revision IS DISTINCT FROM parent THEN RAISE EXCEPTION 'catalog changed, recalculate from current rows'; END IF;
 SELECT model_revision INTO STRICT prev_model FROM catalog.growth_model WHERE run_id=rid;
 FOR i IN 1..cardinality(names) LOOP
   label:=names[i];
   PERFORM 1 FROM catalog.dataset WHERE run_id=rid AND name=label FOR UPDATE;
   IF NOT FOUND OR bodies[i] IS NULL OR octet_length(bodies[i])=0 THEN RAISE EXCEPTION 'missing dataset %',label; END IF;
   IF label='constants_id_v2.csv' THEN
     IF v2 IS NULL OR jsonb_array_length(v2)<2 OR v2->0->>0 IS DISTINCT FROM 'id'
        OR EXISTS (SELECT FROM jsonb_array_elements(v2) WITH ORDINALITY x(v,n) WHERE n>1
                   AND (v->>0 IS NULL OR v->>0 !~ '^[0-9]+$' OR jsonb_array_length(v)<>jsonb_array_length(v2->0))) THEN
       RAISE EXCEPTION 'invalid V2 rows';
     END IF;
     doc:=v2;
   ELSE
     doc:=convert_from(bodies[i],'UTF8')::jsonb;
   END IF;
   IF label=ANY(ARRAY['song_data.json','song_data_raw.json']) THEN
     IF EXISTS(SELECT FROM jsonb_array_elements(doc) v WHERE NOT v ?& ARRAY['id','level_1','level_2','level_3','level_4','level_5','shelf_status']
         OR v->>'id' !~ '^[1-9][0-9]*$' OR v->>'shelf_status' NOT IN ('0','1','2'))
         OR NOT EXISTS(SELECT FROM jsonb_array_elements(doc) v WHERE v->>'shelf_status'='0') THEN
       RAISE EXCEPTION 'invalid daily song rows';
     END IF;
     SELECT array_agg(v->>'id' ORDER BY n) INTO song_ids FROM jsonb_array_elements(doc) WITH ORDINALITY x(v,n);
     IF cardinality(song_ids)<>(SELECT count(DISTINCT k) FROM unnest(song_ids) k)
        OR (prior_ids IS NOT NULL AND prior_ids<>song_ids)
        OR EXISTS (SELECT FROM catalog.item old WHERE old.run_id=rid AND old.name=label
                   AND NOT old.song_id=ANY(song_ids))
        OR EXISTS (SELECT FROM catalog.song_alias WHERE run_id=rid AND legacy_id::text=ANY(song_ids)) THEN
       RAISE EXCEPTION 'existing identity lost, duplicated or reassigned';
     END IF;
     prior_ids:=song_ids;
   END IF;
   INSERT INTO catalog.song_history
     SELECT rid,parent,label,original_bytes,prev_model,prev.created_at
       FROM catalog.dataset WHERE run_id=rid AND name=label ON CONFLICT DO NOTHING;
   DELETE FROM catalog.item WHERE run_id=rid AND name=label;
   IF label='rating_structured_with_ids.json' THEN
     INSERT INTO catalog.item(run_id,name,ordinal,attributes) VALUES(rid,label,0,doc-'songs');
     INSERT INTO catalog.item(run_id,name,ordinal,external_key,song_id,level,attributes)
         SELECT rid,label,n,k,v->>'id',v->>'level',v
           FROM json_each(convert_from(bodies[i],'UTF8')::json->'songs') WITH ORDINALITY x(k,v,n);
     GET DIAGNOSTICS row_total=ROW_COUNT;
     IF row_total<1 THEN RAISE EXCEPTION 'empty rating catalog'; END IF;
     row_total:=row_total+1;
   ELSIF label IN ('title_catalog_cache.json','title_song_relations.json','cn_song_positions.json','catalog_constants.json',
               'song_id2tjapath.json','ourtaiko_charts.json','taiko_song_database.json',
               'analyze_result_filtered.json','branch_audio_manifest.json') THEN
     IF doc IS NULL OR doc IN ('{}'::jsonb,'[]'::jsonb,'null'::jsonb) THEN RAISE EXCEPTION 'empty supplement'; END IF;
     INSERT INTO catalog.item(run_id,name,ordinal,attributes) VALUES(rid,label,0,doc);
     row_total:=1;
   ELSE
     INSERT INTO catalog.item(run_id,name,ordinal,song_id,level,attributes)
       SELECT rid,label,n-1,
         CASE WHEN label='constants_id_v2.csv' THEN CASE WHEN n>1 THEN v->>0 END ELSE v->>'id' END,
         CASE WHEN label='constants_id_v2.csv' THEN CASE WHEN n>1 THEN v->>2 END ELSE v->>'level' END,v
       FROM jsonb_array_elements(doc) WITH ORDINALITY x(v,n);
     GET DIAGNOSTICS row_total=ROW_COUNT;
     IF row_total<1 THEN RAISE EXCEPTION 'empty catalog'; END IF;
   END IF;
   UPDATE catalog.dataset SET original_bytes=bodies[i],digest=encode(sha256(bodies[i]),'hex'),
      row_count=row_total,byte_size=octet_length(bodies[i]) WHERE run_id=rid AND name=label;
 END LOOP;
 SELECT 'sha256:'||encode(sha256(string_agg(convert_to(name,'UTF8')||decode('00'||digest,'hex'),
       ''::bytea ORDER BY name COLLATE "C")),'hex') INTO next_rev
   FROM catalog.dataset WHERE run_id=rid AND name IN ('song_data.json','song_data_raw.json',
       'rating_structured_with_ids.json','taiko_goku_onis.json','constants_id_v2.csv');
 UPDATE catalog.release SET revision=next_rev,created_at=now() WHERE run_id=rid;
 IF names && ARRAY['song_data.json','rating_structured_with_ids.json'] THEN
   PERFORM catalog.refresh_growth_model();
 END IF;
 RETURN next_rev;
END
$$;
ALTER FUNCTION catalog.publish_daily(text,text[],bytea[],jsonb) OWNER TO da2_catalog_owner;
REVOKE ALL ON FUNCTION catalog.publish_daily(text,text[],bytea[],jsonb) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION catalog.publish_daily(text,text[],bytea[],jsonb) TO da2_catalog_app;
COMMIT;
