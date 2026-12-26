-- A publication can add hundreds of practice events before autoanalyze.
-- Under run-scoped RLS an unselective player index may then be chosen
-- once per candidate. Keep the correction lookup small even on first use.
CREATE INDEX practice_event_revision ON growth.practice_event(run_id, player, event_key)
    WHERE substr(event_key, 1, 9) = 'revision/';
