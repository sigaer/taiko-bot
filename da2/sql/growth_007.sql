-- Player choices and rebuildable projections of the second R2 round. Purely additive.
CREATE TABLE growth.makina_setting (
    player TEXT NOT NULL,
    name TEXT NOT NULL,
    value TEXT NOT NULL,
    updated_at BIGINT NOT NULL,
    run_id uuid NOT NULL DEFAULT current_setting('taiko.run_id')::uuid,
    PRIMARY KEY(run_id,player,name),
    FOREIGN KEY(run_id,player) REFERENCES growth.player
);
ALTER TABLE growth.makina_setting ENABLE ROW LEVEL SECURITY;
CREATE POLICY runtime ON growth.makina_setting TO da2_growth_app USING (run_id=current_setting('taiko.run_id')::uuid);
GRANT SELECT, INSERT, UPDATE, DELETE ON growth.makina_setting TO da2_growth_app;
CREATE TABLE growth.equipped_item (
    player TEXT NOT NULL,
    slot TEXT NOT NULL,
    item_id TEXT NOT NULL,
    run_id uuid NOT NULL DEFAULT current_setting('taiko.run_id')::uuid,
    PRIMARY KEY(run_id,player,slot),
    FOREIGN KEY(run_id,player,item_id) REFERENCES growth.inventory_entitlement(run_id,player,item_id)
);
ALTER TABLE growth.equipped_item ENABLE ROW LEVEL SECURITY;
CREATE POLICY runtime ON growth.equipped_item TO da2_growth_app USING (run_id=current_setting('taiko.run_id')::uuid);
GRANT SELECT, INSERT, UPDATE, DELETE ON growth.equipped_item TO da2_growth_app;
CREATE TABLE growth.personal_memory (
    player TEXT NOT NULL,
    memory_key TEXT NOT NULL,
    number BIGINT NOT NULL CHECK (number>0),
    kind TEXT NOT NULL,
    chart TEXT NOT NULL DEFAULT '',
    sort_at BIGINT NOT NULL,
    occurred_at BIGINT,
    interval_start BIGINT,
    interval_end BIGINT,
    detail TEXT NOT NULL,
    recorded_at BIGINT NOT NULL,
    updated_at BIGINT NOT NULL,
    revision BIGINT NOT NULL DEFAULT 1 CHECK (revision>0),
    favorite_at BIGINT,
    run_id uuid NOT NULL DEFAULT current_setting('taiko.run_id')::uuid,
    PRIMARY KEY(run_id,player,memory_key),
    UNIQUE(run_id,player,number),
    FOREIGN KEY(run_id,player) REFERENCES growth.player
);
ALTER TABLE growth.personal_memory ENABLE ROW LEVEL SECURITY;
CREATE POLICY runtime ON growth.personal_memory TO da2_growth_app USING (run_id=current_setting('taiko.run_id')::uuid);
GRANT SELECT, INSERT, UPDATE, DELETE ON growth.personal_memory TO da2_growth_app;
CREATE TABLE growth.practice_checklist (
    player TEXT NOT NULL,
    chart TEXT NOT NULL,
    position BIGINT NOT NULL,
    target_id BIGINT,
    role TEXT NOT NULL CHECK (role IN ('warmup','continue','challenge','free')),
    origin TEXT NOT NULL,
    added_at BIGINT NOT NULL,
    run_id uuid NOT NULL DEFAULT current_setting('taiko.run_id')::uuid,
    PRIMARY KEY(run_id,player,chart),
    FOREIGN KEY(run_id,target_id) REFERENCES growth.practice_target(run_id,id),
    FOREIGN KEY(run_id,player) REFERENCES growth.player
);
ALTER TABLE growth.practice_checklist ENABLE ROW LEVEL SECURITY;
CREATE POLICY runtime ON growth.practice_checklist TO da2_growth_app USING (run_id=current_setting('taiko.run_id')::uuid);
GRANT SELECT, INSERT, UPDATE, DELETE ON growth.practice_checklist TO da2_growth_app;
CREATE TABLE growth.makina_review (
    player TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('week','month','season','year')),
    start_at BIGINT NOT NULL,
    end_at BIGINT NOT NULL CHECK (end_at>start_at),
    basis TEXT NOT NULL,
    payload TEXT NOT NULL,
    created_at BIGINT NOT NULL,
    updated_at BIGINT NOT NULL,
    revision BIGINT NOT NULL DEFAULT 1 CHECK (revision>0),
    run_id uuid NOT NULL DEFAULT current_setting('taiko.run_id')::uuid,
    PRIMARY KEY(run_id,player,kind,start_at),
    FOREIGN KEY(run_id,player) REFERENCES growth.player
);
ALTER TABLE growth.makina_review ENABLE ROW LEVEL SECURITY;
CREATE POLICY runtime ON growth.makina_review TO da2_growth_app USING (run_id=current_setting('taiko.run_id')::uuid);
GRANT SELECT, INSERT, UPDATE, DELETE ON growth.makina_review TO da2_growth_app;
CREATE INDEX memory_order ON growth.personal_memory(run_id,player,sort_at,number);
CREATE INDEX memory_kind ON growth.personal_memory(run_id,player,kind,sort_at,number);
CREATE INDEX checklist_order ON growth.practice_checklist(run_id,player,position);
