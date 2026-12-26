-- Rebuildable achievement counters, membership and practice_event pointers.
-- No score, reward, recommendation or player choice is owned by this projection.
CREATE TABLE growth.makina_progress (
    player TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('account','chart','week','gold')),
    name TEXT NOT NULL,
    value TEXT NOT NULL,
    run_id uuid NOT NULL DEFAULT current_setting('taiko.run_id')::uuid,
    PRIMARY KEY(run_id,player,kind,name),
    FOREIGN KEY(run_id,player) REFERENCES growth.player
);
ALTER TABLE growth.makina_progress ENABLE ROW LEVEL SECURITY;
CREATE POLICY runtime ON growth.makina_progress TO da2_growth_app
    USING (run_id=current_setting('taiko.run_id')::uuid)
    WITH CHECK (run_id=current_setting('taiko.run_id')::uuid);
GRANT SELECT, INSERT, UPDATE, DELETE ON growth.makina_progress TO da2_growth_app;
CREATE INDEX practice_event_kind_order ON growth.practice_event(run_id,player,kind,id);
CREATE INDEX practice_event_chart_time ON growth.practice_event(run_id,player,chart,occurred_at,kind)
    WHERE occurred_at IS NOT NULL;
-- A platform request can be redelivered after its sender switches the selected account.
CREATE INDEX makina_visit_request ON growth.makina_visit(run_id,request_key);
CREATE INDEX makina_intent_event ON growth.makina_send_intent(run_id,event_key);
