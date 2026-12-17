-- Admin current-song publication against the normalized core.
-- The Viewer admin page continues to edit the merged song document shape;
-- this transaction converts that document into song/chart/external IDs
-- without touching catalog.item song rows or a stored full-row duplicate.
BEGIN;

CREATE OR REPLACE FUNCTION da2_slim.song_chart_extra(p_song jsonb, p_course integer)
RETURNS jsonb LANGUAGE sql IMMUTABLE AS $$
  SELECT
    CASE WHEN p_song ? 'max_combo' THEN jsonb_build_object('max_combo',p_song->'max_combo'->(p_course-1)) ELSE '{}'::jsonb END
    || CASE WHEN p_song ? 'roll_times' THEN jsonb_build_object('roll_times',p_song->'roll_times'->(p_course-1)) ELSE '{}'::jsonb END
    || CASE WHEN p_song ? 'roll_time' THEN jsonb_build_object('roll_time',p_song->'roll_time'->(p_course-1)) ELSE '{}'::jsonb END
    || CASE WHEN p_song ? 'balloons' THEN jsonb_build_object('balloons',p_song->'balloons'->(p_course-1)) ELSE '{}'::jsonb END
    || CASE WHEN p_song ? 'balloon_num' THEN jsonb_build_object('balloon_num',p_song->'balloon_num'->(p_course-1)) ELSE '{}'::jsonb END
$$;
ALTER FUNCTION da2_slim.song_chart_extra(jsonb,integer) OWNER TO da2_score_owner;
GRANT EXECUTE ON FUNCTION da2_slim.song_chart_extra(jsonb,integer) TO da2_catalog_owner;

CREATE OR REPLACE FUNCTION da2_slim.song_ourtaiko_difficulty(p_song jsonb,p_course integer,p_side text)
RETURNS jsonb LANGUAGE sql IMMUTABLE AS $$
  SELECT CASE WHEN count(*)=0 THEN NULL
              WHEN count(*)=1 THEN (array_agg(x))[1]
              ELSE jsonb_agg(x ORDER BY coalesce(CASE WHEN x->>'difficulty' ~ '^[0-9]+$'
                                                   THEN (x->>'difficulty')::int END,0),
                                       coalesce(x->>'side','single')) END
  FROM jsonb_array_elements(
    CASE WHEN jsonb_typeof(p_song->'ourtaiko_difficulties')='array'
           THEN p_song->'ourtaiko_difficulties' ELSE '[]'::jsonb END
  ) x
  WHERE x->>'difficulty' = p_course::text
    AND lower(coalesce(x->>'side','single'))=lower(p_side)
$$;
ALTER FUNCTION da2_slim.song_ourtaiko_difficulty(jsonb,integer,text) OWNER TO da2_score_owner;
GRANT EXECUTE ON FUNCTION da2_slim.song_ourtaiko_difficulty(jsonb,integer,text) TO da2_catalog_owner;

CREATE OR REPLACE FUNCTION da2_slim.admin_desired_charts(p_run uuid,p_songs jsonb)
RETURNS TABLE(song_id bigint,course smallint,side text,stars smallint,notes integer,
              rating_constant numeric,extra jsonb)
LANGUAGE sql STABLE AS $$
WITH songs AS (
  SELECT (v->>'id')::bigint AS sid, v FROM jsonb_array_elements(p_songs) v
), keys AS (
  SELECT sid, c::smallint AS course, 'single'::text AS side,
         (v->>('level_'||c))::int AS level_n, NULL::int AS entry_level
  FROM songs CROSS JOIN generate_series(1,5) c
  WHERE v->>('level_'||c) ~ '^[0-9]+$' AND (v->>('level_'||c))::int BETWEEN 1 AND 10
  UNION ALL
  SELECT sid, (e->>'difficulty')::smallint, lower(coalesce(e->>'side','single')),
         NULL::int, (e->>'level')::int
  FROM songs CROSS JOIN LATERAL jsonb_array_elements(
    CASE WHEN jsonb_typeof(v->'ourtaiko_difficulties')='array'
           THEN v->'ourtaiko_difficulties' ELSE '[]'::jsonb END
  ) e
  WHERE e->>'difficulty' ~ '^[1-5]$' AND e->>'level' ~ '^[0-9]+$'
    AND (e->>'level')::int BETWEEN 1 AND 10
    AND lower(coalesce(e->>'side','single')) IN ('single','p1','p2')
), grouped AS (
  SELECT sid,course,side,coalesce(max(level_n),max(entry_level)) AS stars
  FROM keys GROUP BY sid,course,side
), v2 AS (
  SELECT (v->>0)::bigint AS song, CASE v->>2 WHEN 'hard' THEN 3 WHEN 'oni' THEN 4 WHEN 'edit' THEN 5 END AS course,
         max(CASE WHEN v->>3 ~ '^[0-9]+$' THEN (v->>3)::int END) AS total_notes,
         max(CASE WHEN v->>5 ~ '^-?[0-9]+(\.[0-9]+)?$' THEN (v->>5)::numeric END) AS main_constant
  FROM catalog.item i CROSS JOIN LATERAL jsonb_array_elements(i.attributes) v
  WHERE i.run_id=p_run AND i.name='constants_id_v2.csv' AND i.ordinal>0
    AND jsonb_typeof(i.attributes)='array' AND v->>0 ~ '^[0-9]+$'
    AND v->>2 IN ('hard','oni','edit')
  GROUP BY 1,2
)
SELECT g.sid,g.course,g.side,g.stars::smallint,
       CASE WHEN g.side='single' THEN coalesce(
         CASE WHEN s.v->'max_combo'->(g.course-1) IS NOT NULL
               AND s.v->'max_combo'->>(g.course-1) ~ '^[0-9]+$'
               AND (s.v->'max_combo'->>(g.course-1))::int > 0
              THEN (s.v->'max_combo'->>(g.course-1))::int END,
         v2.total_notes) END,
       CASE WHEN g.side='single' THEN v2.main_constant END,
       da2_slim.song_chart_extra(s.v,g.course)
       || CASE WHEN da2_slim.song_ourtaiko_difficulty(s.v,g.course,g.side) IS NOT NULL
               THEN jsonb_build_object('ourtaiko_difficulty',
                     da2_slim.song_ourtaiko_difficulty(s.v,g.course,g.side))
               ELSE '{}'::jsonb END
FROM grouped g JOIN songs s ON s.sid=g.sid
LEFT JOIN v2 ON v2.song=g.sid AND v2.course=g.course
WHERE g.stars IS NOT NULL
$$;
ALTER FUNCTION da2_slim.admin_desired_charts(uuid,jsonb) OWNER TO da2_score_owner;
GRANT EXECUTE ON FUNCTION da2_slim.admin_desired_charts(uuid,jsonb) TO da2_catalog_owner;

CREATE OR REPLACE FUNCTION da2_slim.admin_desired_external_ids(p_songs jsonb)
RETURNS TABLE(namespace text,external_id text,song_id bigint)
LANGUAGE sql IMMUTABLE AS $$
  SELECT 'legacy', x, (v->>'id')::bigint
  FROM jsonb_array_elements(p_songs) v
  CROSS JOIN LATERAL jsonb_array_elements_text(
    CASE WHEN jsonb_typeof(v->'legacy_ids')='array' THEN v->'legacy_ids' ELSE '[]'::jsonb END) x
  WHERE x ~ '^[0-9]+$'
  UNION ALL
  SELECT 'ourtaiko', btrim(x), (v->>'id')::bigint
  FROM jsonb_array_elements(p_songs) v
  CROSS JOIN LATERAL jsonb_array_elements_text(
    CASE WHEN jsonb_typeof(v->'ourtaiko_ids')='array' THEN v->'ourtaiko_ids' ELSE '[]'::jsonb END) x
  WHERE btrim(x) <> ''
  UNION ALL
  SELECT 'nijiiro', btrim(v->>'nijiiro_id'), (v->>'id')::bigint
  FROM jsonb_array_elements(p_songs) v
  WHERE v->>'nijiiro_id' ~ '^[0-9]+$'
  UNION ALL
  SELECT 'official', btrim(v->>'official_id'), (v->>'id')::bigint
  FROM jsonb_array_elements(p_songs) v
  WHERE nullif(btrim(v->>'official_id'),'') IS NOT NULL
$$;
ALTER FUNCTION da2_slim.admin_desired_external_ids(jsonb) OWNER TO da2_score_owner;
GRANT EXECUTE ON FUNCTION da2_slim.admin_desired_external_ids(jsonb) TO da2_catalog_owner;

CREATE OR REPLACE FUNCTION catalog.publish_admin_songs(p_parent text,p_songs jsonb)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
 r uuid:=da2_endpoint.authorized_run();
 prior catalog.release%ROWTYPE;
 new_rev text;
 core_rev text;
BEGIN
 IF session_user<>'taiko_viewer' OR r IS NULL
    OR r IS DISTINCT FROM current_setting('taiko.run_id')::uuid
    OR p_parent IS NULL OR jsonb_typeof(p_songs)<>'array'
    OR jsonb_array_length(p_songs)=0 THEN
   RAISE EXCEPTION 'invalid admin catalog publication';
 END IF;
 IF EXISTS (SELECT FROM jsonb_array_elements(p_songs) v
      WHERE v->>'id' !~ '^[1-9][0-9]*$'
        OR NOT (v ?& ARRAY['id','song_name','level_1','level_2','level_3','level_4','level_5','shelf_status'])
        OR v->>'shelf_status' NOT IN ('0','1','2')
        OR coalesce(nullif(btrim(v->>'song_name'),''),nullif(btrim(v->>'song_name_jp'),'')) IS NULL)
    OR (SELECT count(DISTINCT v->>'id') FROM jsonb_array_elements(p_songs) v)
       <> jsonb_array_length(p_songs)
    OR NOT EXISTS (SELECT FROM jsonb_array_elements(p_songs) v WHERE v->>'shelf_status'='0')
    OR EXISTS (SELECT FROM da2_slim.song s WHERE NOT EXISTS
         (SELECT 1 FROM jsonb_array_elements(p_songs) v WHERE (v->>'id')::bigint=s.id)) THEN
   RAISE EXCEPTION 'invalid or lost song rows';
 END IF;
 SELECT * INTO STRICT prior FROM catalog.release WHERE run_id=r FOR UPDATE;
 IF prior.revision IS DISTINCT FROM p_parent THEN RAISE EXCEPTION 'stale catalog'; END IF;
 IF EXISTS (SELECT 1 FROM da2_slim.admin_desired_external_ids(p_songs)
       WHERE namespace<>'official'
       GROUP BY namespace,external_id HAVING count(*)>1)
    OR EXISTS (SELECT 1 FROM da2_slim.admin_desired_external_ids(p_songs) d
       JOIN da2_slim.song s ON d.namespace='legacy' AND d.external_id=s.id::text)
    OR EXISTS (SELECT 1 FROM da2_slim.admin_desired_external_ids(p_songs) d
       JOIN jsonb_array_elements(p_songs) v
         ON d.namespace='legacy' AND d.external_id=v->>'id')
    OR EXISTS (SELECT 1 FROM da2_slim.admin_desired_external_ids(p_songs) d
       JOIN da2_slim.song_external_id e USING(namespace,external_id)
       WHERE e.song_id<>d.song_id
         AND NOT EXISTS (SELECT 1 FROM jsonb_array_elements(p_songs) v
                         WHERE (v->>'id')::bigint=e.song_id)) THEN
   RAISE EXCEPTION 'external identity conflict';
 END IF;
 INSERT INTO da2_slim.song(id,title,title_jp,extra)
 SELECT (v->>'id')::bigint,
        coalesce(nullif(btrim(v->>'song_name'),''),nullif(btrim(v->>'song_name_jp'),'')),
        nullif(btrim(v->>'song_name_jp'),''),
        v - ARRAY['id','song_name','song_name_jp','legacy_ids','ourtaiko_ids','official_id',
                  'nijiiro_id','ourtaiko_difficulties','level_1','level_2','level_3','level_4',
                  'level_5','max_combo','roll_times','roll_time','balloons','balloon_num']
 FROM jsonb_array_elements(p_songs) v
 ON CONFLICT(id) DO UPDATE SET title=EXCLUDED.title,title_jp=EXCLUDED.title_jp,
   extra=EXCLUDED.extra;
 INSERT INTO da2_slim.chart(song_id,course,side,stars,notes,rating_constant,extra)
 SELECT song_id,course,side,stars,notes,rating_constant,extra
 FROM da2_slim.admin_desired_charts(r,p_songs)
 ON CONFLICT(song_id,course,side) DO UPDATE SET stars=EXCLUDED.stars,notes=EXCLUDED.notes,
   rating_constant=EXCLUDED.rating_constant,
   extra=(chart.extra - ARRAY['max_combo','roll_times','roll_time','balloons',
          'balloon_num','ourtaiko_difficulty','catalog_active']) || EXCLUDED.extra;
 UPDATE da2_slim.chart c SET extra=jsonb_set(c.extra,'{catalog_active}','false'::jsonb,true)
 WHERE c.song_id IN (SELECT (v->>'id')::bigint FROM jsonb_array_elements(p_songs) v)
   AND NOT EXISTS (SELECT 1 FROM da2_slim.admin_desired_charts(r,p_songs) d
                   WHERE d.song_id=c.song_id AND d.course=c.course AND d.side=c.side)
   AND EXISTS (SELECT 1 FROM da2_slim.chart_score cs WHERE cs.chart_id=c.id);
 DELETE FROM da2_slim.chart c
 WHERE c.song_id IN (SELECT (v->>'id')::bigint FROM jsonb_array_elements(p_songs) v)
   AND NOT EXISTS (SELECT 1 FROM da2_slim.admin_desired_charts(r,p_songs) d
                   WHERE d.song_id=c.song_id AND d.course=c.course AND d.side=c.side)
   AND NOT EXISTS (SELECT 1 FROM da2_slim.chart_score cs WHERE cs.chart_id=c.id);
 DELETE FROM da2_slim.song_external_id
 WHERE song_id IN (SELECT (v->>'id')::bigint FROM jsonb_array_elements(p_songs) v);
 INSERT INTO da2_slim.song_external_id(namespace,external_id,song_id)
 SELECT d.namespace,d.external_id,d.song_id
 FROM da2_slim.admin_desired_external_ids(p_songs) d
 WHERE d.namespace<>'official' OR NOT EXISTS (
   SELECT 1 FROM da2_slim.admin_desired_external_ids(p_songs) other
   WHERE other.namespace='official' AND other.external_id=d.external_id
     AND other.song_id<>d.song_id);
 core_rev:='sha256:'||encode(sha256(convert_to(p_songs::text,'UTF8')),'hex');
 SELECT 'sha256:'||encode(sha256(string_agg(convert_to(name,'UTF8')||decode('00'||digest,'hex'),
        ''::bytea ORDER BY name COLLATE "C")),'hex') INTO new_rev
 FROM (
   SELECT name,digest FROM catalog.dataset WHERE run_id=r AND name IN
     ('rating_structured_with_ids.json','taiko_goku_onis.json','constants_id_v2.csv')
   UNION ALL SELECT 'core_song_catalog',encode(sha256(convert_to(core_rev,'UTF8')),'hex')
 ) source;
 UPDATE catalog.release SET revision=new_rev,created_at=now() WHERE run_id=r;
 PERFORM catalog.refresh_growth_model_slim(core_rev);
 RETURN new_rev;
END
$$;
ALTER FUNCTION catalog.publish_admin_songs(text,jsonb) OWNER TO da2_catalog_owner;
REVOKE ALL ON FUNCTION catalog.publish_admin_songs(text,jsonb) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION catalog.publish_admin_songs(text,jsonb) TO da2_admin_app;
COMMIT;
