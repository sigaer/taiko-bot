-- New-core publication revision: no legacy catalog JSON reads.
BEGIN;

CREATE OR REPLACE FUNCTION da2_catalog.publish_release(p_parent text, p_core_revision text)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE
 r uuid:=da2_endpoint.authorized_run();
 prev text;
 rating_digest text;
 goku_digest text;
 v2_digest text;
 core_digest text;
 next_rev text;
BEGIN
 IF session_user NOT IN ('taiko_viewer','taiko_bot','taiko_worker') OR r IS NULL
    OR p_parent IS NULL OR p_core_revision IS NULL THEN
   RAISE EXCEPTION 'invalid catalog release';
 END IF;
 SELECT revision INTO STRICT prev FROM catalog.release WHERE run_id=r FOR UPDATE;
 IF prev IS DISTINCT FROM p_parent THEN
   RAISE EXCEPTION 'catalog changed, recalculate from current rows';
 END IF;
 SELECT encode(sha256(convert_to(document::text,'UTF8')),'hex')
   INTO rating_digest FROM da2_catalog.rating_document;
 SELECT digest INTO goku_digest FROM da2_catalog.shared_dataset
  WHERE name='taiko_goku_onis.json';
 IF goku_digest IS NULL THEN goku_digest:=''; END IF;
 WITH v2 AS (
   SELECT c.song_id,c.course,s.title,c.notes,k.sub_constant_1,k.main_constant,
          k.sub_constant_2,k.stamina,k.handspeed,k.burst,k.complex,k.rhythm
     FROM da2_slim.chart c
     JOIN da2_slim.song s ON s.id=c.song_id
     LEFT JOIN da2_catalog.chart_constant k ON k.chart_id=c.id
    WHERE c.side='single' AND c.course IN (3,4,5) AND c.rating_constant IS NOT NULL
 )
 SELECT encode(sha256(convert_to(coalesce(jsonb_agg(
          jsonb_build_array(song_id,course,title,notes,sub_constant_1,main_constant,
                            sub_constant_2,stamina,handspeed,burst,complex,rhythm)
          ORDER BY song_id,course),'[]'::jsonb)::text,'UTF8')),'hex')
   INTO v2_digest FROM v2;
 core_digest:=encode(sha256(convert_to(p_core_revision,'UTF8')),'hex');
 SELECT 'sha256:'||encode(sha256(string_agg(
          convert_to(name,'UTF8')||decode('00'||digest,'hex'),
          ''::bytea ORDER BY name COLLATE "C")),'hex') INTO next_rev
   FROM (SELECT 'rating_structured_with_ids.json' name,rating_digest digest
         UNION ALL SELECT 'taiko_goku_onis.json',goku_digest
         UNION ALL SELECT 'constants_id_v2.csv',v2_digest
         UNION ALL SELECT 'core_song_catalog',core_digest) source;
 UPDATE catalog.release SET revision=next_rev,created_at=now() WHERE run_id=r;
 RETURN next_rev;
END
$$;
ALTER FUNCTION da2_catalog.publish_release(text,text) OWNER TO da2_catalog_owner;
REVOKE ALL ON FUNCTION da2_catalog.publish_release(text,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION da2_catalog.publish_release(text,text) TO da2_catalog_app;
GRANT EXECUTE ON FUNCTION da2_catalog.publish_release(text,text) TO da2_admin_app;
COMMIT;
