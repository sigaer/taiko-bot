-- Reference destination, independent of OurTaiko's existing application schema.
-- The exporter includes this DDL and all rows in one transaction.
CREATE SCHEMA IF NOT EXISTS ourtaiko_handoff;
CREATE TABLE IF NOT EXISTS ourtaiko_handoff.batch (
    id uuid PRIMARY KEY,
    source_run uuid NOT NULL,
    catalog_revision text NOT NULL,
    catalog_digest text NOT NULL,
    exported_at timestamptz NOT NULL,
    schema_version integer NOT NULL CHECK (schema_version=1)
);
CREATE TABLE IF NOT EXISTS ourtaiko_handoff.song (
    batch_id uuid REFERENCES ourtaiko_handoff.batch,
    id bigint NOT NULL,
    nijiiro_id bigint,
    title text NOT NULL,
    title_jp text NOT NULL,
    metadata jsonb NOT NULL CHECK (jsonb_typeof(metadata)='object'),
    PRIMARY KEY(batch_id,id)
);
CREATE TABLE IF NOT EXISTS ourtaiko_handoff.song_id (
    batch_id uuid NOT NULL,
    namespace text NOT NULL CHECK(namespace IN ('local','legacy','ourtaiko','official','nijiiro')),
    external_id text NOT NULL,
    song_id bigint NOT NULL,
    PRIMARY KEY(batch_id,namespace,external_id,song_id),
    FOREIGN KEY(batch_id,song_id) REFERENCES ourtaiko_handoff.song
);
CREATE TABLE IF NOT EXISTS ourtaiko_handoff.chart (
    batch_id uuid NOT NULL,
    song_id bigint NOT NULL,
    course smallint NOT NULL CHECK(course BETWEEN 1 AND 5),
    side text NOT NULL CHECK(side IN ('single','p1','p2')),
    stars smallint NOT NULL CHECK(stars BETWEEN 1 AND 10),
    notes bigint CHECK(notes >= 0),
    metadata jsonb NOT NULL,
    PRIMARY KEY(batch_id,song_id,course,side),
    FOREIGN KEY(batch_id,song_id) REFERENCES ourtaiko_handoff.song
);
CREATE TABLE IF NOT EXISTS ourtaiko_handoff.source_account (
    batch_id uuid REFERENCES ourtaiko_handoff.batch,
    source_id text NOT NULL,
    ourtaiko_user_id text NOT NULL,
    account_kind text NOT NULL CHECK(account_kind IN ('real','manual','merged')),
    region text NOT NULL CHECK(region IN ('cn','overseas','unknown')),
    authority_kind text NOT NULL CHECK(authority_kind IN ('managed','current_only')),
    PRIMARY KEY(batch_id,source_id)
);
CREATE TABLE IF NOT EXISTS ourtaiko_handoff.snapshot (
    batch_id uuid NOT NULL,
    source_id text NOT NULL,
    snapshot_key text NOT NULL,
    kind text NOT NULL CHECK(kind IN ('current','history')),
    revision text NOT NULL,
    source_digest text NOT NULL,
    state text NOT NULL CHECK(state IN ('full','implicit_full','delta','unknown')),
    time_basis text NOT NULL,
    observed_at text,
    mtime_ns bigint NOT NULL,
    ctime_ns bigint NOT NULL,
    payload jsonb NOT NULL,
    ordering jsonb NOT NULL,
    PRIMARY KEY(batch_id,source_id,snapshot_key),
    FOREIGN KEY(batch_id,source_id) REFERENCES ourtaiko_handoff.source_account
);
CREATE TABLE IF NOT EXISTS ourtaiko_handoff.chart_score (
    batch_id uuid NOT NULL,
    source_id text NOT NULL,
    snapshot_key text NOT NULL,
    ordinal integer NOT NULL,
    song_id bigint NOT NULL,
    course smallint NOT NULL,
    side text NOT NULL DEFAULT 'single',
    high_score bigint,
    good_cnt bigint,
    ok_cnt bigint,
    ng_cnt bigint,
    combo_cnt bigint,
    pound_cnt bigint,
    best_score_rank bigint,
    stage_cnt bigint,
    clear_cnt bigint,
    full_combo_cnt bigint,
    dondaful_combo_cnt bigint,
    raw_row jsonb NOT NULL,
    PRIMARY KEY(batch_id,source_id,snapshot_key,ordinal),
    FOREIGN KEY(batch_id,source_id,snapshot_key) REFERENCES ourtaiko_handoff.snapshot,
    FOREIGN KEY(batch_id,song_id,course,side) REFERENCES ourtaiko_handoff.chart
);
-- Unresolved rows are never assigned to a title candidate or a fabricated chart.
CREATE TABLE IF NOT EXISTS ourtaiko_handoff.unresolved_score (
    batch_id uuid NOT NULL,
    source_id text NOT NULL,
    snapshot_key text NOT NULL,
    ordinal integer NOT NULL,
    reason text NOT NULL,
    raw_row jsonb NOT NULL,
    PRIMARY KEY(batch_id,source_id,snapshot_key,ordinal),
    FOREIGN KEY(batch_id,source_id,snapshot_key) REFERENCES ourtaiko_handoff.snapshot
);
