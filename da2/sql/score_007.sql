CREATE TABLE score.live_watch (
    chart text NOT NULL,
    start_sequence bigint NOT NULL,
    run_id uuid NOT NULL DEFAULT current_setting('taiko.run_id')::uuid,
    scope_key text NOT NULL DEFAULT current_setting('taiko.scope_key'),
    PRIMARY KEY(run_id,scope_key,chart)
);
ALTER TABLE score.live_watch ENABLE ROW LEVEL SECURITY;
CREATE POLICY runtime ON score.live_watch TO da2_score_app USING (run_id=current_setting('taiko.run_id')::uuid AND scope_key=current_setting('taiko.scope_key'));
GRANT SELECT, INSERT, UPDATE, DELETE ON score.live_watch TO da2_score_app;
CREATE TABLE score.live_receipt (
    publication text NOT NULL,
    sequence bigint NOT NULL,
    manifest text NOT NULL,
    meta text NOT NULL,
    checksum text NOT NULL,
    run_id uuid NOT NULL DEFAULT current_setting('taiko.run_id')::uuid,
    scope_key text NOT NULL DEFAULT current_setting('taiko.scope_key'),
    PRIMARY KEY(run_id,scope_key,publication),
    UNIQUE(run_id,scope_key,sequence)
);
ALTER TABLE score.live_receipt ENABLE ROW LEVEL SECURITY;
CREATE POLICY runtime ON score.live_receipt TO da2_score_app USING (run_id=current_setting('taiko.run_id')::uuid AND scope_key=current_setting('taiko.scope_key'));
GRANT SELECT, INSERT, UPDATE, DELETE ON score.live_receipt TO da2_score_app;
CREATE TABLE score.live_chart (
    publication text NOT NULL,
    chart text NOT NULL,
    rows text NOT NULL,
    checksum text NOT NULL,
    run_id uuid NOT NULL DEFAULT current_setting('taiko.run_id')::uuid,
    scope_key text NOT NULL DEFAULT current_setting('taiko.scope_key'),
    PRIMARY KEY(run_id,scope_key,publication,chart)
);
ALTER TABLE score.live_chart ENABLE ROW LEVEL SECURITY;
CREATE POLICY runtime ON score.live_chart TO da2_score_app USING (run_id=current_setting('taiko.run_id')::uuid AND scope_key=current_setting('taiko.scope_key'));
GRANT SELECT, INSERT, UPDATE, DELETE ON score.live_chart TO da2_score_app;
CREATE TABLE score.hiroba_receipt (
 player text,commit_id text,payload jsonb NOT NULL,run_id uuid NOT NULL DEFAULT current_setting('taiko.run_id')::uuid,PRIMARY KEY(run_id,player,commit_id)
);
ALTER TABLE score.hiroba_receipt ENABLE ROW LEVEL SECURITY;
CREATE POLICY runtime ON score.hiroba_receipt TO da2_score_app USING (run_id=current_setting('taiko.run_id')::uuid);
GRANT SELECT,INSERT ON score.hiroba_receipt TO da2_score_app;
