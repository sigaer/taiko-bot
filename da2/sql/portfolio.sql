CREATE TABLE portfolio.document_node (
    run_id uuid NOT NULL,
    partition_key text NOT NULL,
    document_id text NOT NULL,
    path text NOT NULL,
    kind text NOT NULL,
    string_value text,
    numeric_text text,
    flag boolean,
    PRIMARY KEY(run_id,partition_key,document_id,path),
    FOREIGN KEY(run_id,partition_key) REFERENCES portfolio.partition
);

CREATE TABLE portfolio.export_line (
    run_id uuid NOT NULL,
    partition_key text NOT NULL,
    relation_name text,
    ordinal bigint,
    digest text NOT NULL,
    original_bytes bytea NOT NULL,
    PRIMARY KEY(run_id,partition_key,relation_name,ordinal),
    FOREIGN KEY(run_id,partition_key) REFERENCES portfolio.partition,
    CHECK(encode(sha256(original_bytes),'hex')=digest)
);

CREATE TABLE portfolio.shard (
    run_id uuid NOT NULL,
    partition_key text NOT NULL,
    scope_key text,
    source_hash text NOT NULL,
    logical_hash text NOT NULL,
    table_count integer NOT NULL,
    PRIMARY KEY(run_id,partition_key,scope_key),
    FOREIGN KEY(run_id,partition_key) REFERENCES portfolio.partition
);

CREATE TABLE portfolio.shard_table (
    run_id uuid NOT NULL,
    partition_key text NOT NULL,
    scope_key text,
    name text,
    row_count bigint NOT NULL,
    PRIMARY KEY(run_id,partition_key,scope_key,name),
    FOREIGN KEY(run_id,partition_key) REFERENCES portfolio.partition
);

CREATE TABLE portfolio.batches (
    run_id uuid NOT NULL,
    partition_key text NOT NULL,
    scope_key text,
    source_rowid bigint NOT NULL,
    id text NOT NULL,
    snapshot text NOT NULL,
    fingerprint text NOT NULL,
    sequence bigint,
    material_document text NOT NULL,
    baseline_document text NOT NULL,
    state_document text NOT NULL,
    PRIMARY KEY(run_id,partition_key,scope_key,id),
    FOREIGN KEY(run_id,partition_key) REFERENCES portfolio.partition,
    UNIQUE(run_id,scope_key,source_rowid),
    FOREIGN KEY(run_id,partition_key,scope_key) REFERENCES portfolio.shard
);

CREATE TABLE portfolio.events (
    run_id uuid NOT NULL,
    partition_key text NOT NULL,
    scope_key text,
    source_rowid bigint NOT NULL,
    batch text NOT NULL,
    action text NOT NULL,
    type text NOT NULL,
    source text NOT NULL,
    body_document text NOT NULL,
    PRIMARY KEY(run_id,partition_key,scope_key,batch,action,type,source),
    FOREIGN KEY(run_id,partition_key) REFERENCES portfolio.partition,
    UNIQUE(run_id,scope_key,source_rowid),
    FOREIGN KEY(run_id,partition_key,scope_key) REFERENCES portfolio.shard
);

CREATE TABLE portfolio.bot_sheet_delivery (
    run_id uuid NOT NULL,
    partition_key text NOT NULL,
    scope_key text,
    source_rowid bigint NOT NULL,
    id bigint NOT NULL,
    batch text NOT NULL,
    actions_document text NOT NULL,
    at text NOT NULL,
    growth_document text,
    PRIMARY KEY(run_id,partition_key,scope_key,id),
    FOREIGN KEY(run_id,partition_key) REFERENCES portfolio.partition,
    UNIQUE(run_id,scope_key,source_rowid),
    FOREIGN KEY(run_id,partition_key,scope_key) REFERENCES portfolio.shard
);

CREATE TABLE portfolio.publication_head (
    run_id uuid NOT NULL,
    partition_key text NOT NULL,
    scope_key text,
    source_rowid bigint NOT NULL,
    id bigint NOT NULL,
    sequence bigint,
    snapshot text NOT NULL,
    fingerprint text NOT NULL,
    baseline_document text NOT NULL,
    PRIMARY KEY(run_id,partition_key,scope_key,id),
    FOREIGN KEY(run_id,partition_key) REFERENCES portfolio.partition,
    UNIQUE(run_id,scope_key,source_rowid),
    FOREIGN KEY(run_id,partition_key,scope_key) REFERENCES portfolio.shard
);

CREATE TABLE portfolio.prepared_pool (
    run_id uuid NOT NULL,
    partition_key text NOT NULL,
    scope_key text,
    source_rowid bigint NOT NULL,
    id bigint NOT NULL,
    token text NOT NULL,
    expiry text,
    result_document text NOT NULL,
    PRIMARY KEY(run_id,partition_key,scope_key,id),
    FOREIGN KEY(run_id,partition_key) REFERENCES portfolio.partition,
    UNIQUE(run_id,scope_key,source_rowid),
    FOREIGN KEY(run_id,partition_key,scope_key) REFERENCES portfolio.shard
);

GRANT SELECT,INSERT ON portfolio.document_node,
    portfolio.export_line,
    portfolio.shard,
    portfolio.shard_table,
    portfolio.batches,
    portfolio.events,
    portfolio.bot_sheet_delivery,
    portfolio.publication_head,
    portfolio.prepared_pool TO da2_portfolio_loader;
