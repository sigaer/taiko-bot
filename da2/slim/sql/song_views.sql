-- Read projections used by existing song-catalog API consumers.
-- They assemble API fields from the normalized six-table model; they never
-- read catalog.dataset/item or a stored full-song duplicate.
BEGIN;

CREATE OR REPLACE FUNCTION da2_slim.normalize_chart_arrays(p_attributes jsonb)
RETURNS jsonb LANGUAGE sql IMMUTABLE AS $$
  SELECT coalesce(p_attributes,'{}'::jsonb)
    || CASE WHEN jsonb_typeof(coalesce(p_attributes,'{}'::jsonb)->'roll_times')='array'
                 AND NOT EXISTS (SELECT 1 FROM jsonb_array_elements(
                   coalesce(p_attributes,'{}'::jsonb)->'roll_times') e
                   WHERE jsonb_typeof(e) <> 'null')
            THEN '{"roll_times":null}'::jsonb ELSE '{}'::jsonb END
    || CASE WHEN jsonb_typeof(coalesce(p_attributes,'{}'::jsonb)->'roll_time')='array'
                 AND NOT EXISTS (SELECT 1 FROM jsonb_array_elements(
                   coalesce(p_attributes,'{}'::jsonb)->'roll_time') e
                   WHERE jsonb_typeof(e) <> 'null')
            THEN '{"roll_time":null}'::jsonb ELSE '{}'::jsonb END
    || CASE WHEN jsonb_typeof(coalesce(p_attributes,'{}'::jsonb)->'balloons')='array'
                 AND NOT EXISTS (SELECT 1 FROM jsonb_array_elements(
                   coalesce(p_attributes,'{}'::jsonb)->'balloons') e
                   WHERE jsonb_typeof(e) <> 'null')
            THEN '{"balloons":null}'::jsonb ELSE '{}'::jsonb END
    || CASE WHEN jsonb_typeof(coalesce(p_attributes,'{}'::jsonb)->'balloon_num')='array'
                 AND NOT EXISTS (SELECT 1 FROM jsonb_array_elements(
                   coalesce(p_attributes,'{}'::jsonb)->'balloon_num') e
                   WHERE jsonb_typeof(e) <> 'null')
            THEN '{"balloon_num":null}'::jsonb ELSE '{}'::jsonb END
$$;
GRANT EXECUTE ON FUNCTION da2_slim.normalize_chart_arrays(jsonb) TO da2_catalog_app,da2_score_app;

CREATE OR REPLACE VIEW da2_slim.song_data_item AS
WITH active_chart AS (
  SELECT c.* FROM da2_slim.chart c
  WHERE coalesce((c.extra->>'catalog_active')::boolean, true)
), single AS (
  SELECT song_id,
         jsonb_object_agg(course::text, jsonb_build_object(
           'stars',stars,'notes',notes,'extra',extra)) AS charts
  FROM active_chart WHERE side='single' GROUP BY song_id
), diffs AS (
  SELECT c.song_id,
         jsonb_agg(x ORDER BY coalesce((x->>'difficulty')::int,0),
                             coalesce(x->>'side','single')) AS items
  FROM active_chart c
  CROSS JOIN LATERAL jsonb_array_elements(
    CASE WHEN jsonb_typeof(c.extra->'ourtaiko_difficulty')='array'
           THEN c.extra->'ourtaiko_difficulty'
         WHEN c.extra ? 'ourtaiko_difficulty'
           THEN jsonb_build_array(c.extra->'ourtaiko_difficulty')
         ELSE '[]'::jsonb END
  ) x
  WHERE c.extra ? 'ourtaiko_difficulty'
  GROUP BY c.song_id
), ext AS (
  SELECT song_id,
         coalesce(jsonb_agg(external_id ORDER BY external_id)
                  FILTER (WHERE namespace='ourtaiko'),'[]'::jsonb) AS ourtaiko,
         coalesce(jsonb_agg(CASE WHEN namespace='legacy' AND external_id ~ '^[0-9]+$'
                                 THEN external_id::bigint END
                            ORDER BY CASE WHEN namespace='legacy' AND external_id ~ '^[0-9]+$'
                                          THEN external_id::bigint END)
                  FILTER (WHERE namespace='legacy' AND external_id ~ '^[0-9]+$'),'[]'::jsonb) AS legacy,
         (SELECT external_id FROM da2_slim.song_external_id
          WHERE song_id=e.song_id AND namespace='official' ORDER BY external_id LIMIT 1) AS official,
         (SELECT external_id::bigint FROM da2_slim.song_external_id
          WHERE song_id=e.song_id AND namespace='nijiiro' ORDER BY external_id LIMIT 1) AS nijiiro
  FROM da2_slim.song_external_id e GROUP BY song_id
)
SELECT s.id,
       (row_number() OVER (ORDER BY s.id) - 1)::integer AS ordinal,
       da2_slim.normalize_chart_arrays((s.extra
        || jsonb_build_object('id',s.id,'song_name',s.title,
                              'song_name_jp',coalesce(s.title_jp,''))
        || jsonb_build_object(
             'level_1',coalesce(sing.charts->'1'->'stars','"-"'::jsonb),
             'level_2',coalesce(sing.charts->'2'->'stars','"-"'::jsonb),
             'level_3',coalesce(sing.charts->'3'->'stars','"-"'::jsonb),
             'level_4',coalesce(sing.charts->'4'->'stars','"-"'::jsonb),
             'level_5',coalesce(sing.charts->'5'->'stars','"-"'::jsonb),
             'max_combo',jsonb_build_array(
               CASE WHEN sing.charts->'1' IS NULL THEN '"-"'::jsonb
                    WHEN sing.charts->'1'->'extra' ? 'max_combo'
                      THEN sing.charts->'1'->'extra'->'max_combo'
                    WHEN jsonb_typeof(sing.charts->'1'->'notes')='number'
                      THEN sing.charts->'1'->'notes'
                    ELSE '"-"'::jsonb END,
               CASE WHEN sing.charts->'2' IS NULL THEN '"-"'::jsonb
                    WHEN sing.charts->'2'->'extra' ? 'max_combo'
                      THEN sing.charts->'2'->'extra'->'max_combo'
                    WHEN jsonb_typeof(sing.charts->'2'->'notes')='number'
                      THEN sing.charts->'2'->'notes'
                    ELSE '"-"'::jsonb END,
               CASE WHEN sing.charts->'3' IS NULL THEN '"-"'::jsonb
                    WHEN sing.charts->'3'->'extra' ? 'max_combo'
                      THEN sing.charts->'3'->'extra'->'max_combo'
                    WHEN jsonb_typeof(sing.charts->'3'->'notes')='number'
                      THEN sing.charts->'3'->'notes'
                    ELSE '"-"'::jsonb END,
               CASE WHEN sing.charts->'4' IS NULL THEN '"-"'::jsonb
                    WHEN sing.charts->'4'->'extra' ? 'max_combo'
                      THEN sing.charts->'4'->'extra'->'max_combo'
                    WHEN jsonb_typeof(sing.charts->'4'->'notes')='number'
                      THEN sing.charts->'4'->'notes'
                    ELSE '"-"'::jsonb END,
               CASE WHEN sing.charts->'5' IS NULL THEN '"-"'::jsonb
                    WHEN sing.charts->'5'->'extra' ? 'max_combo'
                      THEN sing.charts->'5'->'extra'->'max_combo'
                    WHEN jsonb_typeof(sing.charts->'5'->'notes')='number'
                      THEN sing.charts->'5'->'notes'
                    ELSE '"-"'::jsonb END),
             'roll_times',jsonb_build_array(
               CASE WHEN sing.charts->'1' IS NULL THEN 'null'::jsonb
                    WHEN sing.charts->'1'->'extra' ? 'roll_times'
                      THEN sing.charts->'1'->'extra'->'roll_times'
                    ELSE 'null'::jsonb END,
               CASE WHEN sing.charts->'2' IS NULL THEN 'null'::jsonb
                    WHEN sing.charts->'2'->'extra' ? 'roll_times'
                      THEN sing.charts->'2'->'extra'->'roll_times'
                    ELSE 'null'::jsonb END,
               CASE WHEN sing.charts->'3' IS NULL THEN 'null'::jsonb
                    WHEN sing.charts->'3'->'extra' ? 'roll_times'
                      THEN sing.charts->'3'->'extra'->'roll_times'
                    ELSE 'null'::jsonb END,
               CASE WHEN sing.charts->'4' IS NULL THEN 'null'::jsonb
                    WHEN sing.charts->'4'->'extra' ? 'roll_times'
                      THEN sing.charts->'4'->'extra'->'roll_times'
                    ELSE 'null'::jsonb END,
               CASE WHEN sing.charts->'5' IS NULL THEN 'null'::jsonb
                    WHEN sing.charts->'5'->'extra' ? 'roll_times'
                      THEN sing.charts->'5'->'extra'->'roll_times'
                    ELSE 'null'::jsonb END),
             'roll_time',jsonb_build_array(
               CASE WHEN sing.charts->'1' IS NULL THEN 'null'::jsonb
                    WHEN sing.charts->'1'->'extra' ? 'roll_time'
                      THEN sing.charts->'1'->'extra'->'roll_time'
                    ELSE 'null'::jsonb END,
               CASE WHEN sing.charts->'2' IS NULL THEN 'null'::jsonb
                    WHEN sing.charts->'2'->'extra' ? 'roll_time'
                      THEN sing.charts->'2'->'extra'->'roll_time'
                    ELSE 'null'::jsonb END,
               CASE WHEN sing.charts->'3' IS NULL THEN 'null'::jsonb
                    WHEN sing.charts->'3'->'extra' ? 'roll_time'
                      THEN sing.charts->'3'->'extra'->'roll_time'
                    ELSE 'null'::jsonb END,
               CASE WHEN sing.charts->'4' IS NULL THEN 'null'::jsonb
                    WHEN sing.charts->'4'->'extra' ? 'roll_time'
                      THEN sing.charts->'4'->'extra'->'roll_time'
                    ELSE 'null'::jsonb END,
               CASE WHEN sing.charts->'5' IS NULL THEN 'null'::jsonb
                    WHEN sing.charts->'5'->'extra' ? 'roll_time'
                      THEN sing.charts->'5'->'extra'->'roll_time'
                    ELSE 'null'::jsonb END),
             'balloons',jsonb_build_array(
               CASE WHEN sing.charts->'1' IS NULL THEN 'null'::jsonb
                    WHEN sing.charts->'1'->'extra' ? 'balloons'
                      THEN sing.charts->'1'->'extra'->'balloons'
                    ELSE 'null'::jsonb END,
               CASE WHEN sing.charts->'2' IS NULL THEN 'null'::jsonb
                    WHEN sing.charts->'2'->'extra' ? 'balloons'
                      THEN sing.charts->'2'->'extra'->'balloons'
                    ELSE 'null'::jsonb END,
               CASE WHEN sing.charts->'3' IS NULL THEN 'null'::jsonb
                    WHEN sing.charts->'3'->'extra' ? 'balloons'
                      THEN sing.charts->'3'->'extra'->'balloons'
                    ELSE 'null'::jsonb END,
               CASE WHEN sing.charts->'4' IS NULL THEN 'null'::jsonb
                    WHEN sing.charts->'4'->'extra' ? 'balloons'
                      THEN sing.charts->'4'->'extra'->'balloons'
                    ELSE 'null'::jsonb END,
               CASE WHEN sing.charts->'5' IS NULL THEN 'null'::jsonb
                    WHEN sing.charts->'5'->'extra' ? 'balloons'
                      THEN sing.charts->'5'->'extra'->'balloons'
                    ELSE 'null'::jsonb END),
             'balloon_num',jsonb_build_array(
               CASE WHEN sing.charts->'1' IS NULL THEN 'null'::jsonb
                    WHEN sing.charts->'1'->'extra' ? 'balloon_num'
                      THEN sing.charts->'1'->'extra'->'balloon_num'
                    ELSE 'null'::jsonb END,
               CASE WHEN sing.charts->'2' IS NULL THEN 'null'::jsonb
                    WHEN sing.charts->'2'->'extra' ? 'balloon_num'
                      THEN sing.charts->'2'->'extra'->'balloon_num'
                    ELSE 'null'::jsonb END,
               CASE WHEN sing.charts->'3' IS NULL THEN 'null'::jsonb
                    WHEN sing.charts->'3'->'extra' ? 'balloon_num'
                      THEN sing.charts->'3'->'extra'->'balloon_num'
                    ELSE 'null'::jsonb END,
               CASE WHEN sing.charts->'4' IS NULL THEN 'null'::jsonb
                    WHEN sing.charts->'4'->'extra' ? 'balloon_num'
                      THEN sing.charts->'4'->'extra'->'balloon_num'
                    ELSE 'null'::jsonb END,
               CASE WHEN sing.charts->'5' IS NULL THEN 'null'::jsonb
                    WHEN sing.charts->'5'->'extra' ? 'balloon_num'
                      THEN sing.charts->'5'->'extra'->'balloon_num'
                    ELSE 'null'::jsonb END))
        || jsonb_build_object(
             'ourtaiko_ids',coalesce(ext.ourtaiko,'[]'::jsonb),
             'official_id',coalesce(ext.official,''))
        || CASE WHEN jsonb_array_length(coalesce(ext.legacy,'[]'::jsonb))>0
                THEN jsonb_build_object('legacy_ids',ext.legacy)
                ELSE '{}'::jsonb END
        || jsonb_build_object('nijiiro_id',ext.nijiiro)
        || CASE WHEN diffs.items IS NOT NULL
                THEN jsonb_build_object('ourtaiko_difficulties',diffs.items)
                ELSE '{}'::jsonb END
       )) AS attributes
FROM da2_slim.song s
LEFT JOIN single sing ON sing.song_id=s.id
LEFT JOIN diffs ON diffs.song_id=s.id
LEFT JOIN ext ON ext.song_id=s.id;

CREATE OR REPLACE VIEW da2_slim.song_raw_item AS
WITH active_chart AS (
  SELECT c.* FROM da2_slim.chart c
  WHERE coalesce((c.extra->>'catalog_active')::boolean, true)
), single AS (
  SELECT song_id,
         jsonb_object_agg(course::text, jsonb_build_object(
           'stars',stars,'notes',notes,'extra',extra)) AS charts
  FROM active_chart WHERE side='single' GROUP BY song_id
), ext AS (
  SELECT song_id,
         coalesce(jsonb_agg(external_id ORDER BY external_id)
                  FILTER (WHERE namespace='ourtaiko'),'[]'::jsonb) AS ourtaiko,
         coalesce(jsonb_agg(CASE WHEN namespace='legacy' AND external_id ~ '^[0-9]+$'
                                 THEN external_id::bigint END
                            ORDER BY CASE WHEN namespace='legacy' AND external_id ~ '^[0-9]+$'
                                          THEN external_id::bigint END)
                  FILTER (WHERE namespace='legacy' AND external_id ~ '^[0-9]+$'),'[]'::jsonb) AS legacy,
         (SELECT external_id FROM da2_slim.song_external_id
          WHERE song_id=e.song_id AND namespace='official' ORDER BY external_id LIMIT 1) AS official,
         (SELECT external_id::bigint FROM da2_slim.song_external_id
          WHERE song_id=e.song_id AND namespace='nijiiro' ORDER BY external_id LIMIT 1) AS nijiiro
  FROM da2_slim.song_external_id e GROUP BY song_id
)
SELECT s.id,
       (row_number() OVER (ORDER BY s.id) - 1)::integer AS ordinal,
       da2_slim.normalize_chart_arrays((s.extra - 'arcade_availability'
        || jsonb_build_object('id',s.id,'song_name',s.title,
                              'song_name_jp',coalesce(s.title_jp,''))
        || jsonb_build_object(
             'level_1',CASE WHEN sing.charts->'1' IS NULL THEN '"-"'::jsonb
                            WHEN jsonb_typeof(sing.charts->'1'->'extra'->'source_stars') <> 'null'
                              THEN sing.charts->'1'->'extra'->'source_stars'
                            ELSE '"-"'::jsonb END,
             'level_2',CASE WHEN sing.charts->'2' IS NULL THEN '"-"'::jsonb
                            WHEN jsonb_typeof(sing.charts->'2'->'extra'->'source_stars') <> 'null'
                              THEN sing.charts->'2'->'extra'->'source_stars'
                            ELSE '"-"'::jsonb END,
             'level_3',CASE WHEN sing.charts->'3' IS NULL THEN '"-"'::jsonb
                            WHEN jsonb_typeof(sing.charts->'3'->'extra'->'source_stars') <> 'null'
                              THEN sing.charts->'3'->'extra'->'source_stars'
                            ELSE '"-"'::jsonb END,
             'level_4',CASE WHEN sing.charts->'4' IS NULL THEN '"-"'::jsonb
                            WHEN jsonb_typeof(sing.charts->'4'->'extra'->'source_stars') <> 'null'
                              THEN sing.charts->'4'->'extra'->'source_stars'
                            ELSE '"-"'::jsonb END,
             'level_5',CASE WHEN sing.charts->'5' IS NULL THEN '"-"'::jsonb
                            WHEN jsonb_typeof(sing.charts->'5'->'extra'->'source_stars') <> 'null'
                              THEN sing.charts->'5'->'extra'->'source_stars'
                            ELSE '"-"'::jsonb END,
             'max_combo',jsonb_build_array(
               CASE WHEN sing.charts->'1' IS NULL THEN '"-"'::jsonb
                    WHEN sing.charts->'1'->'extra' ? 'max_combo'
                      THEN sing.charts->'1'->'extra'->'max_combo'
                    WHEN jsonb_typeof(sing.charts->'1'->'notes')='number'
                      THEN sing.charts->'1'->'notes'
                    ELSE '"-"'::jsonb END,
               CASE WHEN sing.charts->'2' IS NULL THEN '"-"'::jsonb
                    WHEN sing.charts->'2'->'extra' ? 'max_combo'
                      THEN sing.charts->'2'->'extra'->'max_combo'
                    WHEN jsonb_typeof(sing.charts->'2'->'notes')='number'
                      THEN sing.charts->'2'->'notes'
                    ELSE '"-"'::jsonb END,
               CASE WHEN sing.charts->'3' IS NULL THEN '"-"'::jsonb
                    WHEN sing.charts->'3'->'extra' ? 'max_combo'
                      THEN sing.charts->'3'->'extra'->'max_combo'
                    WHEN jsonb_typeof(sing.charts->'3'->'notes')='number'
                      THEN sing.charts->'3'->'notes'
                    ELSE '"-"'::jsonb END,
               CASE WHEN sing.charts->'4' IS NULL THEN '"-"'::jsonb
                    WHEN sing.charts->'4'->'extra' ? 'max_combo'
                      THEN sing.charts->'4'->'extra'->'max_combo'
                    WHEN jsonb_typeof(sing.charts->'4'->'notes')='number'
                      THEN sing.charts->'4'->'notes'
                    ELSE '"-"'::jsonb END,
               CASE WHEN sing.charts->'5' IS NULL THEN '"-"'::jsonb
                    WHEN sing.charts->'5'->'extra' ? 'max_combo'
                      THEN sing.charts->'5'->'extra'->'max_combo'
                    WHEN jsonb_typeof(sing.charts->'5'->'notes')='number'
                      THEN sing.charts->'5'->'notes'
                    ELSE '"-"'::jsonb END),
             'roll_times',jsonb_build_array(
               CASE WHEN sing.charts->'1' IS NULL THEN 'null'::jsonb
                    WHEN sing.charts->'1'->'extra' ? 'roll_times'
                      THEN sing.charts->'1'->'extra'->'roll_times'
                    ELSE 'null'::jsonb END,
               CASE WHEN sing.charts->'2' IS NULL THEN 'null'::jsonb
                    WHEN sing.charts->'2'->'extra' ? 'roll_times'
                      THEN sing.charts->'2'->'extra'->'roll_times'
                    ELSE 'null'::jsonb END,
               CASE WHEN sing.charts->'3' IS NULL THEN 'null'::jsonb
                    WHEN sing.charts->'3'->'extra' ? 'roll_times'
                      THEN sing.charts->'3'->'extra'->'roll_times'
                    ELSE 'null'::jsonb END,
               CASE WHEN sing.charts->'4' IS NULL THEN 'null'::jsonb
                    WHEN sing.charts->'4'->'extra' ? 'roll_times'
                      THEN sing.charts->'4'->'extra'->'roll_times'
                    ELSE 'null'::jsonb END,
               CASE WHEN sing.charts->'5' IS NULL THEN 'null'::jsonb
                    WHEN sing.charts->'5'->'extra' ? 'roll_times'
                      THEN sing.charts->'5'->'extra'->'roll_times'
                    ELSE 'null'::jsonb END),
             'roll_time',jsonb_build_array(
               CASE WHEN sing.charts->'1' IS NULL THEN 'null'::jsonb
                    WHEN sing.charts->'1'->'extra' ? 'roll_time'
                      THEN sing.charts->'1'->'extra'->'roll_time'
                    ELSE 'null'::jsonb END,
               CASE WHEN sing.charts->'2' IS NULL THEN 'null'::jsonb
                    WHEN sing.charts->'2'->'extra' ? 'roll_time'
                      THEN sing.charts->'2'->'extra'->'roll_time'
                    ELSE 'null'::jsonb END,
               CASE WHEN sing.charts->'3' IS NULL THEN 'null'::jsonb
                    WHEN sing.charts->'3'->'extra' ? 'roll_time'
                      THEN sing.charts->'3'->'extra'->'roll_time'
                    ELSE 'null'::jsonb END,
               CASE WHEN sing.charts->'4' IS NULL THEN 'null'::jsonb
                    WHEN sing.charts->'4'->'extra' ? 'roll_time'
                      THEN sing.charts->'4'->'extra'->'roll_time'
                    ELSE 'null'::jsonb END,
               CASE WHEN sing.charts->'5' IS NULL THEN 'null'::jsonb
                    WHEN sing.charts->'5'->'extra' ? 'roll_time'
                      THEN sing.charts->'5'->'extra'->'roll_time'
                    ELSE 'null'::jsonb END),
             'balloons',jsonb_build_array(
               CASE WHEN sing.charts->'1' IS NULL THEN 'null'::jsonb
                    WHEN sing.charts->'1'->'extra' ? 'balloons'
                      THEN sing.charts->'1'->'extra'->'balloons'
                    ELSE 'null'::jsonb END,
               CASE WHEN sing.charts->'2' IS NULL THEN 'null'::jsonb
                    WHEN sing.charts->'2'->'extra' ? 'balloons'
                      THEN sing.charts->'2'->'extra'->'balloons'
                    ELSE 'null'::jsonb END,
               CASE WHEN sing.charts->'3' IS NULL THEN 'null'::jsonb
                    WHEN sing.charts->'3'->'extra' ? 'balloons'
                      THEN sing.charts->'3'->'extra'->'balloons'
                    ELSE 'null'::jsonb END,
               CASE WHEN sing.charts->'4' IS NULL THEN 'null'::jsonb
                    WHEN sing.charts->'4'->'extra' ? 'balloons'
                      THEN sing.charts->'4'->'extra'->'balloons'
                    ELSE 'null'::jsonb END,
               CASE WHEN sing.charts->'5' IS NULL THEN 'null'::jsonb
                    WHEN sing.charts->'5'->'extra' ? 'balloons'
                      THEN sing.charts->'5'->'extra'->'balloons'
                    ELSE 'null'::jsonb END),
             'balloon_num',jsonb_build_array(
               CASE WHEN sing.charts->'1' IS NULL THEN 'null'::jsonb
                    WHEN sing.charts->'1'->'extra' ? 'balloon_num'
                      THEN sing.charts->'1'->'extra'->'balloon_num'
                    ELSE 'null'::jsonb END,
               CASE WHEN sing.charts->'2' IS NULL THEN 'null'::jsonb
                    WHEN sing.charts->'2'->'extra' ? 'balloon_num'
                      THEN sing.charts->'2'->'extra'->'balloon_num'
                    ELSE 'null'::jsonb END,
               CASE WHEN sing.charts->'3' IS NULL THEN 'null'::jsonb
                    WHEN sing.charts->'3'->'extra' ? 'balloon_num'
                      THEN sing.charts->'3'->'extra'->'balloon_num'
                    ELSE 'null'::jsonb END,
               CASE WHEN sing.charts->'4' IS NULL THEN 'null'::jsonb
                    WHEN sing.charts->'4'->'extra' ? 'balloon_num'
                      THEN sing.charts->'4'->'extra'->'balloon_num'
                    ELSE 'null'::jsonb END,
               CASE WHEN sing.charts->'5' IS NULL THEN 'null'::jsonb
                    WHEN sing.charts->'5'->'extra' ? 'balloon_num'
                      THEN sing.charts->'5'->'extra'->'balloon_num'
                    ELSE 'null'::jsonb END))
        || jsonb_build_object(
             'ourtaiko_ids',coalesce(ext.ourtaiko,'[]'::jsonb),
             'official_id',coalesce(ext.official,''))
        || CASE WHEN jsonb_array_length(coalesce(ext.legacy,'[]'::jsonb))>0
                THEN jsonb_build_object('legacy_ids',ext.legacy)
                ELSE '{}'::jsonb END
        || jsonb_build_object('nijiiro_id',ext.nijiiro)
       )) AS attributes
FROM da2_slim.song s
LEFT JOIN single sing ON sing.song_id=s.id
LEFT JOIN ext ON ext.song_id=s.id;

REVOKE ALL ON da2_slim.song_data_item, da2_slim.song_raw_item FROM PUBLIC;
GRANT SELECT ON da2_slim.song_data_item, da2_slim.song_raw_item TO da2_catalog_app, da2_score_app;
COMMIT;
