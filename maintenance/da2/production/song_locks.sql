-- The Viewer never acquires the score role. Serialize with both binding retirement
-- and the native Publication lease and resolve the source from the current binding.
CREATE SEQUENCE IF NOT EXISTS score.viewer_lock_seq START 1000000001;
CREATE OR REPLACE FUNCTION identity.song_locks(p_user numeric,p_source text)
RETURNS TABLE(song_no integer,level integer) LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
 SELECT l.song_no,l.level FROM score.web_song_locks l
 JOIN identity.web_taiko_bindings b USING(run_id,user_id,taiko_id)
 WHERE l.run_id=da2_endpoint.authorized_run() AND l.user_id=p_user AND l.taiko_id=p_source
 AND b.is_current=1 AND b.source<>'manual' AND l.is_locked=1
 AND NOT EXISTS(SELECT FROM identity.web_taiko_binding_revocations x WHERE x.run_id=b.run_id AND x.binding_id=b.id)
$$;
CREATE OR REPLACE FUNCTION identity.song_lock(p_user numeric,p_binding numeric,p_source text,p_song integer,p_level integer,p_locked boolean)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE r uuid := da2_endpoint.authorized_run();
BEGIN
 IF r IS NULL OR p_song IS NULL OR p_song<1 OR p_level IS NULL OR p_level NOT BETWEEN 1 AND 5
 OR p_locked IS NULL OR p_source IS NULL OR length(p_source)>128 OR p_source !~ '^[a-zA-Z0-9_-]+$'
 THEN RAISE EXCEPTION 'invalid lock request'; END IF;
 PERFORM pg_advisory_xact_lock(hashtextextended(r::text||'/binding/'||p_user,0));
 PERFORM pg_advisory_xact_lock(hashtextextended('score/'||r::text||'/'||p_source,0));
 IF NOT EXISTS(SELECT FROM identity.web_taiko_bindings b WHERE b.run_id=r AND b.id=p_binding
    AND b.user_id=p_user AND b.taiko_id=p_source AND b.source<>'manual' AND b.is_current=1
    AND (b.source<>'wahlap' OR b.taiko_id ~ '^[0-9]{1,25}$'))
 OR EXISTS(SELECT FROM identity.web_taiko_binding_revocations WHERE run_id=r AND binding_id=p_binding)
 OR EXISTS(SELECT FROM identity.web_taiko_bindings WHERE run_id=r AND user_id=p_user AND id<>p_binding AND is_current=1)
 THEN RETURN false; END IF;
 IF p_locked THEN
   INSERT INTO score.web_song_locks(run_id,partition_key,id,user_id,taiko_id,song_no,level,is_locked,created_at,updated_at)
   VALUES(r,'runtime',nextval('score.viewer_lock_seq'),p_user,p_source,p_song,p_level,1,localtimestamp,localtimestamp)
   ON CONFLICT(run_id,user_id,taiko_id,song_no,level) DO UPDATE SET is_locked=1,updated_at=localtimestamp;
 ELSE
   UPDATE score.web_song_locks SET is_locked=0,updated_at=localtimestamp
   WHERE run_id=r AND user_id=p_user AND taiko_id=p_source AND song_no=p_song AND level=p_level AND is_locked=1;
 END IF;
 RETURN true;
END $$;
REVOKE ALL ON FUNCTION identity.song_locks(numeric,text),identity.song_lock(numeric,numeric,text,integer,integer,boolean) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION identity.song_locks(numeric,text),identity.song_lock(numeric,numeric,text,integer,integer,boolean) TO da2_identity_app;
