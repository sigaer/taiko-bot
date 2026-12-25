-- Celebrations handed to the network and not yet confirmed. Short-lived and rebuildable: no reward or score facts.
CREATE TABLE growth.makina_send_intent (
    player TEXT NOT NULL,
    event_key TEXT NOT NULL,
    attempt TEXT NOT NULL,
    claimed_at BIGINT NOT NULL,
    state TEXT NOT NULL DEFAULT 'sending' CHECK (state IN ('sending','unknown')),
    run_id uuid NOT NULL DEFAULT current_setting('taiko.run_id')::uuid,
    PRIMARY KEY(run_id,player,event_key),
    FOREIGN KEY(run_id,player) REFERENCES growth.player
);
ALTER TABLE growth.makina_send_intent ENABLE ROW LEVEL SECURITY;
CREATE POLICY runtime ON growth.makina_send_intent TO da2_growth_app USING (run_id=current_setting('taiko.run_id')::uuid);
GRANT SELECT, INSERT, UPDATE, DELETE ON growth.makina_send_intent TO da2_growth_app;
