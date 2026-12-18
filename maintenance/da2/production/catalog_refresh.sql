BEGIN;
CREATE TABLE catalog.song_history (
 run_id uuid NOT NULL, revision text NOT NULL, name text NOT NULL,
 original_bytes bytea NOT NULL, growth_revision text NOT NULL, published_at timestamptz NOT NULL,
 PRIMARY KEY(run_id,revision,name)
);
REVOKE ALL ON catalog.song_history FROM PUBLIC;
-- Only append mappings from an already staged official input. Never edit an existing identity.
CREATE FUNCTION catalog.publish_songs(p_input text,p_parent text,p_songs bytea,p_raw bytea,p_growth text)
 RETURNS integer LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE
 rid uuid := da2_endpoint.authorized_run();
 prior catalog.release%ROWTYPE;
 old_count int;
 old_growth text;
 names text[] := ARRAY['song_data.json','song_data_raw.json'];
 docs bytea[] := ARRAY[p_songs,p_raw];
 body jsonb;
 added int;
 incoming jsonb;
 previous_ids jsonb;
 new_revision text;
BEGIN
 IF session_user<>'taiko_worker' OR rid IS NULL OR p_growth !~ '^[0-9a-f]{64}$' OR p_growth IS NULL THEN
  RAISE EXCEPTION 'unexpected publisher';
 END IF;
 SELECT * INTO STRICT prior FROM catalog.release WHERE run_id=rid FOR UPDATE;
 IF prior.revision IS DISTINCT FROM p_parent THEN RAISE EXCEPTION 'stale catalog'; END IF;
 SELECT model_revision INTO STRICT old_growth FROM catalog.growth_model WHERE run_id=rid;
 SELECT charts INTO STRICT incoming FROM catalog.ourtaiko_input WHERE run_id=rid AND digest=p_input;
 FOR i IN 1..2 LOOP
  SELECT row_count INTO STRICT old_count FROM catalog.dataset WHERE run_id=rid AND name=names[i];
  IF docs[i] IS NULL OR octet_length(docs[i])>16777216 THEN RAISE EXCEPTION 'invalid document'; END IF;
  body := convert_from(docs[i],'UTF8')::jsonb;
  added := jsonb_array_length(body)-old_count;
  IF added NOT BETWEEN 1 AND 256 OR EXISTS(
    SELECT FROM catalog.item WHERE run_id=rid AND name=names[i] AND attributes IS DISTINCT FROM body->ordinal
  ) OR (SELECT count(DISTINCT v->>'id') FROM jsonb_array_elements(body) v)<>jsonb_array_length(body)
    THEN RAISE EXCEPTION 'existing catalog conflict'; END IF;
  IF i=1 THEN
   previous_ids := jsonb_path_query_array(body,'$[*].id');
  ELSIF previous_ids IS DISTINCT FROM jsonb_path_query_array(body,'$[*].id') THEN
   RAISE EXCEPTION 'different song order';
  END IF;
  IF EXISTS (
    SELECT FROM jsonb_array_elements(body) WITH ORDINALITY a(v,n)
    WHERE n>old_count AND (v->>'id' !~ '^[1-9][0-9]{0,8}$' OR v->>'catalog_source' IS DISTINCT FROM 'ourtaiko'
      OR v ?| ARRAY['tja_path','audio_path','legacy_ids']
      OR EXISTS (SELECT FROM catalog.song_alias WHERE run_id=rid AND legacy_id=(v->>'id')::bigint)
      OR NOT EXISTS (SELECT FROM jsonb_array_elements(incoming) c
          WHERE c->>'id'=v->'ourtaiko_ids'->>0))
  ) THEN RAISE EXCEPTION 'unverified addition'; END IF;
  INSERT INTO catalog.song_history SELECT rid,prior.revision,name,original_bytes,old_growth,prior.created_at
    FROM catalog.dataset WHERE run_id=rid AND name=names[i];
  UPDATE catalog.dataset SET byte_size=octet_length(docs[i]),row_count=jsonb_array_length(body),
    original_bytes=docs[i],digest=encode(sha256(docs[i]),'hex') WHERE run_id=rid AND name=names[i];
  INSERT INTO catalog.item(run_id,name,ordinal,song_id,attributes)
   SELECT rid,names[i],n-1,v->>'id',v FROM jsonb_array_elements(body) WITH ORDINALITY a(v,n) WHERE n>old_count;
 END LOOP;
 SELECT 'sha256:'||encode(sha256(string_agg(convert_to(name,'UTF8')||decode('00'||digest,'hex'),
      ''::bytea ORDER BY name COLLATE "C")),'hex') INTO new_revision
   FROM catalog.dataset WHERE run_id=rid AND name IN ('song_data.json','song_data_raw.json',
     'rating_structured_with_ids.json','taiko_goku_onis.json','constants_id_v2.csv');
 UPDATE catalog.release SET revision=new_revision,created_at=now() WHERE run_id=rid;
 UPDATE catalog.growth_model SET model_revision=p_growth WHERE run_id=rid;
 RETURN added;
END
$$;
REVOKE ALL ON FUNCTION catalog.publish_songs(text,text,bytea,bytea,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION catalog.publish_songs(text,text,bytea,bytea,text) TO da2_catalog_app;
COMMIT;
