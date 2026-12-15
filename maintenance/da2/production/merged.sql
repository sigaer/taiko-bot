-- The Bot may refresh only the virtual slot for this exact selection. Members
-- are read under their own shared leases, never granted a write by this function.
BEGIN;
CREATE OR REPLACE FUNCTION score.admit_merged(owner_key text,sid text,members text[],profile text)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE r uuid:=da2_endpoint.authorized_run(); k text:='score/'||encode(sha256(convert_to(sid,'UTF8')),'hex');
 expected text:='u0_'||replace(owner_key,':','_'); typ text; baseline text;
BEGIN
 IF length(expected)>128 THEN expected:='u0_'||encode(sha256(convert_to(owner_key,'UTF8')),'hex'); END IF;
 IF session_user<>'taiko_bot' OR r IS NULL OR r IS DISTINCT FROM current_setting('taiko.run_id')::uuid
    OR coalesce(owner_key,'') !~ '^(onebot_v11|qq_official):[A-Za-z0-9_-]{1,128}$'
    OR sid IS DISTINCT FROM expected OR coalesce(cardinality(members),0) NOT BETWEEN 2 AND 128
    OR (SELECT count(DISTINCT m) FROM unnest(members) m WHERE m ~ '^[0-9]{1,25}$')<>cardinality(members)
 THEN RAISE EXCEPTION 'invalid merged source'; END IF;
 PERFORM pg_advisory_xact_lock(hashtextextended('score/'||r||'/'||sid,0));
 PERFORM pg_advisory_xact_lock(hashtextextended('principal/'||r||'/'||owner_key,0));
 IF NOT EXISTS(SELECT FROM principal.binding_states WHERE run_id=r AND identity_key=owner_key AND current_virtual=1)
 OR NOT EXISTS(SELECT FROM principal.bindings WHERE run_id=r AND qq=owner_key AND is_current=1 AND id=profile)
 OR (SELECT array_agg(id::text ORDER BY slot_index) FROM principal.bindings WHERE run_id=r AND qq=owner_key)
        IS DISTINCT FROM members
 OR EXISTS(SELECT FROM score.taiko_source_lifecycle WHERE run_id=r AND taiko_id=sid)
 THEN RAISE EXCEPTION 'binding changed'; END IF;
 SELECT kind INTO typ FROM score.source WHERE run_id=r AND partition_key=k AND source_id=sid;
 IF typ='managed' THEN RETURN typ; END IF;
 IF typ='current_only' THEN
    SELECT c.digest INTO baseline FROM score.current_seal c JOIN score.observation o
       USING(run_id,partition_key,source_id,revision,digest)
       WHERE c.run_id=r AND c.partition_key=k AND c.source_id=sid AND o.ordinal=0
       AND o.logical_name='current' AND o.writer_source='merged-bind' AND coalesce(o.source_account,sid)=sid;
    IF baseline IS NULL THEN RAISE EXCEPTION 'unverified merged baseline'; END IF;
 ELSIF typ IS NOT NULL OR EXISTS(SELECT FROM score.source WHERE source_id=sid)
 OR EXISTS(SELECT FROM score.deleted_bundle WHERE source_id=sid) THEN
    RAISE EXCEPTION 'excluded source';
 END IF;
 INSERT INTO score.native_origin(run_id,partition_key,source_id,baseline_digest) VALUES(r,k,sid,baseline);
 IF typ='current_only' THEN
    UPDATE score.source SET kind='managed' WHERE run_id=r AND partition_key=k AND source_id=sid;
 END IF;
 RETURN coalesce(typ,'new');
END $$;
ALTER FUNCTION score.admit_merged(text,text,text[],text) OWNER TO da2_score_owner;
REVOKE ALL ON FUNCTION score.admit_merged(text,text,text[],text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION score.admit_merged(text,text,text[],text) TO da2_score_app;
COMMIT;
