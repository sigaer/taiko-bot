-- Executed once inside the draw-guess import transaction. No runtime DDL.
GRANT SELECT,INSERT,UPDATE(user_id),DELETE ON admin.web_daily_visitors TO da2_admin_app;
CREATE POLICY viewer_visits ON admin.web_daily_visitors TO da2_admin_app
 USING (run_id=da2_endpoint.authorized_run()) WITH CHECK (run_id=da2_endpoint.authorized_run());
GRANT SELECT ON ugc.chart_ugc_moderation_logs TO da2_ugc_app;
GRANT SELECT, INSERT ON ugc.chart_tip_reports TO da2_ugc_app;
CREATE SEQUENCE ugc.report_seq START 1000001;
ALTER SEQUENCE ugc.report_seq OWNER TO da2_ugc_owner;
GRANT USAGE ON SEQUENCE ugc.report_seq TO da2_ugc_app;
SELECT setval('ugc.report_seq',greatest(1000001,coalesce(max(report_id),0)::bigint+1),false)
 FROM ugc.chart_tip_reports;

CREATE TABLE control.draw_guess_game (
 run_id uuid PRIMARY KEY REFERENCES control.migration_run,
 revision bigint NOT NULL DEFAULT 1,
 next_id integer NOT NULL CHECK(next_id>0),
 players jsonb NOT NULL CHECK(jsonb_typeof(players)='object')
);
CREATE TABLE control.draw_guess_record (
 run_id uuid NOT NULL REFERENCES control.draw_guess_game,
 id integer NOT NULL CHECK(id>0),
 record jsonb NOT NULL CHECK(record ? 'id' AND (record->>'id')::integer=id),
 image bytea NOT NULL CHECK(octet_length(image)>8),
 PRIMARY KEY(run_id,id)
);
CREATE TABLE control.draw_guess_history (
 run_id uuid NOT NULL REFERENCES control.draw_guess_game, revision bigint NOT NULL,
 record jsonb NOT NULL, image bytea NOT NULL, saved_at timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY(run_id,revision)
);
DO $$
DECLARE t regclass;
BEGIN
 FOREACH t IN ARRAY ARRAY['control.draw_guess_game'::regclass,'control.draw_guess_record'::regclass,
   'control.draw_guess_history'::regclass] LOOP
   EXECUTE format('ALTER TABLE %s OWNER TO da2_control_owner',t);
   EXECUTE format('ALTER TABLE %s ENABLE ROW LEVEL SECURITY',t);
   EXECUTE format('CREATE POLICY game ON %s TO da2_control_app USING
      (run_id=da2_endpoint.authorized_run() AND session_user IN (''taiko_bot'',''taiko_viewer''))',t);
 END LOOP;
END $$;
GRANT SELECT,UPDATE(revision,next_id,players) ON control.draw_guess_game TO da2_control_app;
GRANT SELECT,INSERT,UPDATE(record,image),DELETE ON control.draw_guess_record TO da2_control_app;
GRANT INSERT ON control.draw_guess_history TO da2_control_app;
