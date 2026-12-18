-- Equivalent to the public catalog enumerator in scripts/lib/ugc-catalog.mjs.
-- Preserve all existing IDs, moderation state and foreign references.
BEGIN;
CREATE FUNCTION catalog.append_chart_registry() RETURNS bigint
 LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE
 rid uuid := da2_endpoint.authorized_run();
 inserted bigint;
BEGIN
 IF session_user <> 'taiko_worker' OR rid IS NULL THEN RAISE EXCEPTION 'not a publisher'; END IF;
 PERFORM pg_advisory_xact_lock(hashtextextended('ugc.registry/'||rid,0));
 IF EXISTS (SELECT FROM ugc.ugc_charts WHERE run_id=rid
    AND source_key IS DISTINCT FROM 'taiko:'||song_id||':'||difficulty_code)
 THEN RAISE EXCEPTION 'ambiguous chart key'; END IF;
 WITH entries AS (
   SELECT song_id::integer AS song, d, 'taiko:'||song_id||':'||d AS k,
     CASE WHEN attributes->>'shelf_status'='1' THEN 'inactive' ELSE 'active' END AS status
   FROM catalog.item CROSS JOIN generate_series(1,5) d
   WHERE run_id=rid AND name='song_data.json' AND song_id=attributes->>'id'
     AND coalesce(nullif(trim(attributes->>('level_'||d)),''),'-') <> '-'
     AND nullif(nullif(trim(attributes->>('level_'||d)),''),'-')::numeric>0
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
END $$;
REVOKE ALL ON FUNCTION catalog.append_chart_registry() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION catalog.append_chart_registry() TO da2_catalog_app;
COMMIT;
