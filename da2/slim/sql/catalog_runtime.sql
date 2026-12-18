-- Catalog publication after song_data/raw move to da2_slim.
-- Deploy this after the six tables and before the first slim catalog update.
BEGIN;

CREATE OR REPLACE FUNCTION catalog.refresh_growth_model_slim(core_revision text) RETURNS void
LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog AS $$
DECLARE r uuid:=da2_endpoint.authorized_run(); doc bytea; data bytea;
BEGIN
 IF session_user NOT IN ('taiko_viewer','taiko_bot','taiko_worker') OR r IS NULL
    OR core_revision IS NULL THEN RAISE EXCEPTION 'invalid catalog writer'; END IF;
 SELECT convert_to('taiko-growth-revision-v2','UTF8')||decode('00','hex')||
   convert_to(artifact_identity,'UTF8')||decode('00','hex')||
   convert_to('core_song_catalog','UTF8')||decode('00','hex')||
   convert_to(core_revision,'UTF8')
   INTO STRICT data
   FROM catalog.growth_model WHERE run_id=r FOR UPDATE;
 SELECT convert_to(document::text,'UTF8') INTO doc FROM da2_catalog.rating_document;
 IF FOUND THEN
   data:=data||decode('00','hex')||convert_to('songs/rating_structured_with_ids.json','UTF8')
     ||decode('00','hex')||doc;
 END IF;
 SELECT original_bytes INTO doc FROM da2_catalog.shared_dataset WHERE name='song_alias.json';
 IF FOUND THEN
   data:=data||decode('00','hex')||convert_to('songs/song_alias.json','UTF8')
     ||decode('00','hex')||doc;
 END IF;
 UPDATE catalog.growth_model SET model_revision=encode(sha256(data),'hex') WHERE run_id=r;
END
$$;
ALTER FUNCTION catalog.refresh_growth_model_slim(text) OWNER TO da2_catalog_owner;
REVOKE ALL ON FUNCTION catalog.refresh_growth_model_slim(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION catalog.refresh_growth_model_slim(text) TO da2_catalog_app;
GRANT EXECUTE ON FUNCTION catalog.refresh_growth_model_slim(text) TO da2_admin_app;

CREATE OR REPLACE FUNCTION catalog.publish_daily_slim(parent text,names text[],bodies bytea[],
    v2 jsonb,core_revision text)
 RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE
 rid uuid:=da2_endpoint.authorized_run();
 prev catalog.release%ROWTYPE;
 doc jsonb;
 label text;
 prev_model text;
 next_rev text;
 row_total integer;
 allowed text[]:=ARRAY['cn_song_positions.json','title_catalog_cache.json',
   'title_song_relations.json','rating_structured_with_ids.json','constants_id_v2.csv',
   'song_score.json','taiko_goku_onis.json','catalog_constants.json','song_id2tjapath.json',
   'ourtaiko_charts.json','taiko_song_database.json','analyze_result_filtered.json',
   'branch_audio_manifest.json'];
BEGIN
 IF session_user<>'taiko_worker' OR rid IS NULL
    OR rid IS DISTINCT FROM current_setting('taiko.run_id')::uuid
    OR core_revision IS NULL
    OR cardinality(names) IS DISTINCT FROM cardinality(bodies)
    OR cardinality(names) IS DISTINCT FROM (SELECT count(DISTINCT n)::integer FROM unnest(names) n)
    OR NOT names <@ allowed THEN
   RAISE EXCEPTION 'invalid slim daily catalog publication';
 END IF;
 IF 'title_catalog_cache.json'=ANY(names) THEN
   PERFORM pg_advisory_xact_lock(hashtextextended('titles/'||rid, 0));
 END IF;
 SELECT * INTO STRICT prev FROM catalog.release WHERE run_id=rid FOR UPDATE;
 IF prev.revision IS DISTINCT FROM parent THEN
   RAISE EXCEPTION 'catalog changed, recalculate from current rows';
 END IF;
 SELECT model_revision INTO STRICT prev_model FROM catalog.growth_model WHERE run_id=rid;
 FOR i IN 1..cardinality(names) LOOP
   label:=names[i];
   PERFORM 1 FROM catalog.dataset WHERE run_id=rid AND name=label FOR UPDATE;
   IF NOT FOUND OR bodies[i] IS NULL OR octet_length(bodies[i])=0 THEN
     RAISE EXCEPTION 'missing dataset %',label;
   END IF;
   IF label='constants_id_v2.csv' THEN
     IF v2 IS NULL OR jsonb_array_length(v2)<2 OR v2->0->>0 IS DISTINCT FROM 'id'
        OR EXISTS (SELECT FROM jsonb_array_elements(v2) WITH ORDINALITY x(v,n) WHERE n>1
                   AND (v->>0 IS NULL OR v->>0 !~ '^[0-9]+$'
                        OR jsonb_array_length(v)<>jsonb_array_length(v2->0))) THEN
       RAISE EXCEPTION 'invalid V2 rows';
     END IF;
     doc:=v2;
   ELSE
     doc:=convert_from(bodies[i],'UTF8')::jsonb;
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
   ELSIF label IN ('title_catalog_cache.json','title_song_relations.json','cn_song_positions.json',
               'catalog_constants.json','song_id2tjapath.json','ourtaiko_charts.json',
               'taiko_song_database.json','analyze_result_filtered.json','branch_audio_manifest.json') THEN
     IF doc IS NULL OR doc IN ('{}'::jsonb,'[]'::jsonb,'null'::jsonb) THEN
       RAISE EXCEPTION 'empty supplement';
     END IF;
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
   FROM (
     SELECT name,digest FROM catalog.dataset WHERE run_id=rid AND name IN
       ('rating_structured_with_ids.json','taiko_goku_onis.json','constants_id_v2.csv')
     UNION ALL
     SELECT 'core_song_catalog',encode(sha256(convert_to(core_revision,'UTF8')),'hex')
   ) source;
 UPDATE catalog.release SET revision=next_rev,created_at=now() WHERE run_id=rid;
 PERFORM catalog.refresh_growth_model_slim(core_revision);
 RETURN next_rev;
END
$$;
ALTER FUNCTION catalog.publish_daily_slim(text,text[],bytea[],jsonb,text) OWNER TO da2_catalog_owner;
REVOKE ALL ON FUNCTION catalog.publish_daily_slim(text,text[],bytea[],jsonb,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION catalog.publish_daily_slim(text,text[],bytea[],jsonb,text) TO da2_catalog_app;

CREATE OR REPLACE FUNCTION catalog.append_chart_registry() RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE
 rid uuid:=da2_endpoint.authorized_run();
 inserted bigint;
BEGIN
 IF session_user<>'taiko_worker' OR rid IS NULL THEN RAISE EXCEPTION 'not a publisher'; END IF;
 PERFORM pg_advisory_xact_lock(hashtextextended('ugc.registry/'||rid,0));
 IF EXISTS (SELECT FROM ugc.ugc_charts WHERE run_id=rid
    AND source_key IS DISTINCT FROM 'taiko:'||song_id||':'||difficulty_code)
 THEN RAISE EXCEPTION 'ambiguous chart key'; END IF;
 WITH entries AS (
   SELECT c.song_id::integer AS song, c.course::integer AS d,
     'taiko:'||c.song_id||':'||c.course AS k,
     CASE WHEN s.extra->>'shelf_status'='1' THEN 'inactive' ELSE 'active' END AS status
   FROM da2_slim.chart c JOIN da2_slim.song s ON s.id=c.song_id
   WHERE c.side='single' AND coalesce((c.extra->>'catalog_active')::boolean,true)
     AND c.stars BETWEEN 1 AND 10
 ), rev AS (
   SELECT left(encode(sha256(convert_to(string_agg(k||'|'||status,E'\n' ORDER BY song,d),'UTF8')),'hex'),32) AS v
   FROM entries
 ), missing AS (
   SELECT * FROM entries e WHERE NOT EXISTS (
     SELECT FROM ugc.ugc_charts u WHERE u.run_id=rid AND u.source_key=e.k)
 )
 INSERT INTO ugc.ugc_charts(run_id,partition_key,chart_id,song_id,difficulty_code,
                            source_key,catalog_revision,status,created_at,updated_at)
 SELECT rid,'runtime',(SELECT coalesce(max(chart_id),0) FROM ugc.ugc_charts WHERE run_id=rid)
      +row_number() OVER (ORDER BY song,d),song,d,k,rev.v,status,now(),now()
 FROM missing CROSS JOIN rev;
 GET DIAGNOSTICS inserted = ROW_COUNT;
 RETURN inserted;
END
$$;
REVOKE ALL ON FUNCTION catalog.append_chart_registry() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION catalog.append_chart_registry() TO da2_catalog_app;
COMMIT;
