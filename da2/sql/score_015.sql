-- One key per exact source object. Equal hashes across runs or accounts never merge histories.
CREATE TABLE score.document_key (
    document_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id uuid NOT NULL, partition_key text NOT NULL, source_id text NOT NULL, digest text NOT NULL,
    UNIQUE(run_id,partition_key,source_id,digest),
    FOREIGN KEY(run_id,partition_key,source_id,digest) REFERENCES score.raw_record
);
INSERT INTO score.document_key(run_id,partition_key,source_id,digest)
 SELECT run_id,partition_key,source_id,digest FROM score.raw_record;

CREATE FUNCTION score.index_raw() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
 SET search_path=pg_catalog AS $$
BEGIN
 INSERT INTO score.document_key(run_id,partition_key,source_id,digest)
 VALUES(NEW.run_id,NEW.partition_key,NEW.source_id,NEW.digest);
 RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION score.index_raw() FROM PUBLIC;
CREATE TRIGGER index_raw AFTER INSERT ON score.raw_record FOR EACH ROW EXECUTE FUNCTION score.index_raw();
ALTER TABLE score.document_key ENABLE ROW LEVEL SECURITY;
CREATE POLICY loader ON score.document_key TO da2_score_loader USING(true);
CREATE POLICY runtime ON score.document_key FOR SELECT TO da2_score_app
 USING(run_id=current_setting('taiko.run_id')::uuid AND partition_key IN
 (SELECT p.partition_key FROM score.partition p WHERE p.run_id=current_setting('taiko.run_id')::uuid
  AND p.status='verified'));
GRANT SELECT ON score.document_key TO da2_score_loader,da2_score_app;

-- Preserve the exact logical column order used by the publication and digest readers.
DROP VIEW score.visible_chart, score.visible_field;
DO $$
DECLARE t text; k text; fields text; values_sql text; physical text;
BEGIN
 FOREACH t IN ARRAY ARRAY['chart_score','field_value']
 LOOP
   k := CASE t WHEN 'chart_score' THEN 'ordinal' ELSE 'path' END;
   physical := t||'_compact';
   SELECT string_agg(format('c.%I',attname),',' ORDER BY attnum),
          string_agg(format('NEW.%I',attname),',' ORDER BY attnum)
     INTO fields,values_sql FROM pg_attribute WHERE attrelid=format('score.%I',t)::regclass
         AND attnum>4 AND NOT attisdropped;
   EXECUTE format('DROP POLICY runtime ON score.%I',t);
   EXECUTE format('DROP POLICY block_sealed_insert ON score.%I',t);
   EXECUTE format('DROP POLICY block_sealed_update ON score.%I',t);
   EXECUTE format('ALTER TABLE score.%I ADD COLUMN document_id bigint',t);
   EXECUTE format('UPDATE score.%I c SET document_id=d.document_id FROM score.document_key d
      WHERE (c.run_id,c.partition_key,c.source_id,c.digest)=(d.run_id,d.partition_key,d.source_id,d.digest)',t);
   EXECUTE format('ALTER TABLE score.%I ALTER COLUMN document_id SET NOT NULL,
      ADD FOREIGN KEY(document_id) REFERENCES score.document_key',t);
   EXECUTE format('ALTER TABLE score.%I DROP COLUMN run_id, DROP COLUMN partition_key,
      DROP COLUMN source_id, DROP COLUMN digest',t);
   EXECUTE format('ALTER TABLE score.%I ADD PRIMARY KEY(document_id,%I)',t,k);
   EXECUTE format('ALTER TABLE score.%I RENAME TO %I',t,physical);
   EXECUTE format('CREATE POLICY runtime_read ON score.%I FOR SELECT TO da2_score_app USING
      (document_id IN (SELECT d.document_id FROM score.document_key d))',physical);
   EXECUTE format('CREATE POLICY runtime_create ON score.%I FOR INSERT TO da2_score_app WITH CHECK
      (EXISTS (SELECT FROM score.document_key d WHERE d.document_id=%I.document_id
       AND score.unsealed(d.run_id,d.partition_key)))',physical,physical);
   EXECUTE format('CREATE VIEW score.%I WITH (security_invoker=true) AS
      SELECT d.run_id,d.partition_key,d.source_id,d.digest,%s
      FROM score.document_key d JOIN score.%I c USING(document_id)',t,fields,physical);
   EXECUTE format('CREATE FUNCTION score.%I() RETURNS trigger LANGUAGE plpgsql SECURITY INVOKER
     SET search_path=pg_catalog AS $body$
     DECLARE id bigint;
     BEGIN
      SELECT document_id INTO STRICT id FROM score.document_key
       WHERE (run_id,partition_key,source_id,digest)=(NEW.run_id,NEW.partition_key,NEW.source_id,NEW.digest);
      INSERT INTO score.%I VALUES (%s,id);
      RETURN NEW;
     END $body$', 'write_'||t,physical,values_sql);
   EXECUTE format('REVOKE ALL ON FUNCTION score.%I() FROM PUBLIC','write_'||t);
   EXECUTE format('CREATE TRIGGER project INSTEAD OF INSERT ON score.%I FOR EACH ROW
      EXECUTE FUNCTION score.%I()',t,'write_'||t);
   EXECUTE format('GRANT SELECT,INSERT ON score.%I TO da2_score_loader,da2_score_app',t);
 END LOOP;
END $$;
CREATE VIEW score.visible_chart WITH (security_invoker=true) AS SELECT c.* FROM score.chart_score c
 WHERE EXISTS (SELECT FROM score.visible_document v WHERE
 (v.run_id,v.partition_key,v.source_id,v.digest)=(c.run_id,c.partition_key,c.source_id,c.digest));
CREATE VIEW score.visible_field WITH (security_invoker=true) AS SELECT c.* FROM score.field_value c
 WHERE EXISTS (SELECT FROM score.visible_document v WHERE
 (v.run_id,v.partition_key,v.source_id,v.digest)=(c.run_id,c.partition_key,c.source_id,c.digest));
GRANT SELECT ON score.visible_chart,score.visible_field TO da2_score_app;
