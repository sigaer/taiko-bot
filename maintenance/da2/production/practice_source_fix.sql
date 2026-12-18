-- Restore practice-evidence writes for live real/manual sources after the
-- six-table migration. The old policy referenced legacy score.source and only
-- allowed managed sources, while every score publication checkpoints evidence.
BEGIN;
DO $$
DECLARE t text;
BEGIN
 FOREACH t IN ARRAY ARRAY['live_watch','live_receipt','live_chart','live_shard_source']
 LOOP
   EXECUTE format('DROP POLICY IF EXISTS practice_source ON score.%I', t);
   EXECUTE format('CREATE POLICY practice_source ON score.%I AS RESTRICTIVE TO da2_score_app
      USING (EXISTS (SELECT FROM da2_slim.score_source s WHERE s.id=%I.scope_key))
      WITH CHECK (EXISTS (SELECT FROM da2_slim.score_source s WHERE s.id=%I.scope_key
        AND NOT coalesce((s.extra->>''excluded'')::boolean,false)
        AND NOT coalesce((s.extra->>''deleted'')::boolean,false)))', t, t, t);
 END LOOP;
END $$;
COMMIT;
