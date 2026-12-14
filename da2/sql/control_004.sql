CREATE TABLE control.switch_input (
    run_id uuid, partition_key text, relation_name text, ordinal bigint,
    digest text NOT NULL, original_bytes bytea NOT NULL,
    PRIMARY KEY(run_id,partition_key,relation_name,ordinal),
    FOREIGN KEY(run_id,partition_key) REFERENCES control.partition,
    CHECK (encode(sha256(original_bytes),'hex')=digest)
);
ALTER TABLE control.switch_input ENABLE ROW LEVEL SECURITY;
CREATE POLICY snapshot_loader ON control.switch_input TO da2_control_loader USING (true);
GRANT SELECT, INSERT ON control.switch_input TO da2_control_loader;

CREATE TABLE control.switch_source (
    run_id uuid PRIMARY KEY REFERENCES control.migration_run,
    source_run uuid NOT NULL, partition_key text NOT NULL, digest text NOT NULL,
    FOREIGN KEY(source_run,partition_key) REFERENCES control.partition
);
CREATE TABLE control.group_allow (
    run_id uuid REFERENCES control.switch_source, bot_id text, group_id text,
    PRIMARY KEY(run_id,bot_id,group_id)
);
CREATE TABLE control.feature_switch (
    run_id uuid REFERENCES control.switch_source, group_id text, feature text,
    enabled boolean NOT NULL, updated_at bigint NOT NULL,
    PRIMARY KEY(run_id,group_id,feature)
);
CREATE TABLE control.message_claim (
    run_id uuid REFERENCES control.switch_source, kind text CHECK(kind IN ('switch','routing')),
    key_hash text CHECK(length(key_hash)=64), created double precision NOT NULL,
    PRIMARY KEY(run_id,kind,key_hash)
);
CREATE TABLE control.recent_game (
    run_id uuid REFERENCES control.switch_source, key_hash text CHECK(length(key_hash)=64),
    role text NOT NULL CHECK(role IN ('maimai','taiko','pjsk')), updated double precision NOT NULL,
    PRIMARY KEY(run_id,key_hash)
);
CREATE TABLE control.route_manifest (
    run_id uuid REFERENCES control.switch_source,
    role text CHECK(role IN ('maimai','taiko','pjsk')),
    version bigint GENERATED ALWAYS AS IDENTITY,
    rules jsonb NOT NULL CHECK(jsonb_typeof(rules)='array'),
    exclusions text[] NOT NULL, digest text NOT NULL,
    PRIMARY KEY(run_id,role,version)
);
CREATE TABLE control.route_member (
    run_id uuid REFERENCES control.switch_source, scope_hash text CHECK(length(scope_hash)=64),
    role text CHECK(role IN ('maimai','taiko','pjsk')), worker uuid,
    PRIMARY KEY(run_id,scope_hash,role,worker)
);
DO $$
DECLARE
    rel text;
BEGIN
    FOREACH rel IN ARRAY ARRAY['switch_source','group_allow','feature_switch','message_claim',
                               'recent_game','route_manifest','route_member'] LOOP
        EXECUTE format('ALTER TABLE control.%I ENABLE ROW LEVEL SECURITY',rel);
        EXECUTE format('CREATE POLICY active_run ON control.%I TO da2_control_app,da2_control_loader
                        USING (run_id=current_setting(''taiko.run_id'')::uuid)',rel);
        EXECUTE format('GRANT SELECT ON control.%I TO da2_control_app',rel);
        EXECUTE format('GRANT SELECT,INSERT ON control.%I TO da2_control_loader',rel);
    END LOOP;
END $$;
GRANT INSERT,UPDATE ON control.feature_switch,control.message_claim,control.recent_game TO da2_control_app;
GRANT INSERT ON control.route_manifest TO da2_control_app;
GRANT INSERT,DELETE ON control.route_member TO da2_control_app;
