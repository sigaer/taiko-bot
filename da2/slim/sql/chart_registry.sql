-- Called in the same transaction as the daily catalog publication. The registry
-- identifies a single-player course across all regions. Its id owns the votes,
-- tags and tips, so changing availability must never replace the row.
BEGIN;
CREATE OR REPLACE FUNCTION catalog.append_chart_registry() RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE
 rid uuid:=da2_endpoint.authorized_run();
 inserted bigint;
BEGIN
 IF session_user<>'taiko_worker' OR rid IS NULL OR
    rid IS DISTINCT FROM nullif(current_setting('taiko.run_id',true),'')::uuid
 THEN RAISE EXCEPTION 'not a publisher'; END IF;
 PERFORM pg_advisory_xact_lock(hashtextextended('ugc.registry/'||rid,0));
 IF EXISTS (SELECT FROM ugc.ugc_charts WHERE run_id=rid
    AND source_key IS DISTINCT FROM 'taiko:'||song_id||':'||difficulty_code)
 THEN RAISE EXCEPTION 'ambiguous chart key'; END IF;

 WITH songs AS MATERIALIZED (
   SELECT id,coalesce(extra->>'shelf_status','0') AS shelf,
          extra#>'{arcade_availability,cn}' AS cn,
          extra#>'{arcade_availability,overseas}' AS overseas
   FROM da2_slim.song
 ), entries AS MATERIALIZED (
   SELECT c.song_id::integer AS song, c.course::integer AS d,
     'taiko:'||c.song_id||':'||c.course AS k,
     CASE
       WHEN NOT coalesce((c.extra->>'catalog_active')::boolean,true) THEN 'inactive'
       WHEN s.shelf='2' THEN 'active'
       -- Old catalogs without CN course data use the published course.
       WHEN s.shelf='0' AND (s.cn IS NULL OR
         (s.cn->>'status'='available' AND s.cn->>'freshness' IN ('live','cache')
          AND s.cn->'levels'->>c.course::text ~ '^([1-9]|10)$')) THEN 'active'
       -- An accepted Japanese listing suffices for shared feedback, even
       -- if its Asia or Korea listing is restricted. Check the exact course.
       WHEN s.overseas->>'status'='available_candidate'
         AND s.overseas->>'source'='https://taiko.wiki/api/song'
         AND s.overseas->>'freshness' IN ('live','cache')
         AND nullif(s.overseas->>'snapshot_sha256','') IS NOT NULL
         AND jsonb_typeof(s.overseas->'matches')='array'
         AND s.overseas->'matches' @> '[{"accepted":true,"isDeleted":0}]'::jsonb
         AND s.overseas->'levels'->>c.course::text ~ '^([1-9]|10)$' THEN 'active'
       ELSE 'inactive'
     END AS status
   FROM da2_slim.chart c JOIN songs s ON s.id=c.song_id
   WHERE c.side='single' AND c.stars BETWEEN 1 AND 10
     -- Do not register a withdrawn course for the first time. Existing
     -- courses still need a transition to read-only when they disappear.
     AND (coalesce((c.extra->>'catalog_active')::boolean,true) OR EXISTS (
       SELECT FROM ugc.ugc_charts u WHERE u.run_id=rid
         AND u.source_key='taiko:'||c.song_id||':'||c.course))
 ), rev AS (
   SELECT left(encode(sha256(convert_to(string_agg(k||'|'||status,E'\n' ORDER BY song,d),'UTF8')),'hex'),32) AS v
   FROM entries
 ), changed AS (
   UPDATE ugc.ugc_charts u
      SET status=e.status,catalog_revision=rev.v,updated_at=now()
     FROM entries e CROSS JOIN rev
    WHERE u.run_id=rid AND u.source_key=e.k
      AND u.status IN ('active','inactive') AND u.status<>e.status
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
