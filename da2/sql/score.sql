CREATE TABLE score.source (
    run_id uuid NOT NULL,
    partition_key text NOT NULL,
    source_id text NOT NULL,
    kind text NOT NULL,
    current_present boolean NOT NULL,
    PRIMARY KEY(run_id,partition_key,source_id),
    FOREIGN KEY(run_id,partition_key) REFERENCES score.partition,
    UNIQUE(run_id,source_id)
);

CREATE TABLE score.raw_record (
    run_id uuid NOT NULL,
    partition_key text NOT NULL,
    source_id text NOT NULL,
    digest text NOT NULL,
    byte_size bigint NOT NULL,
    original_bytes bytea NOT NULL,
    PRIMARY KEY(run_id,partition_key,source_id,digest),
    FOREIGN KEY(run_id,partition_key) REFERENCES score.partition,
    FOREIGN KEY(run_id,partition_key,source_id) REFERENCES score.source,
    CHECK(octet_length(original_bytes)=byte_size AND encode(sha256(original_bytes),'hex')=digest)
);

CREATE TABLE score.material (
    run_id uuid NOT NULL,
    partition_key text NOT NULL,
    source_id text NOT NULL,
    logical_name text NOT NULL,
    digest text NOT NULL,
    mtime_ns bigint NOT NULL,
    ctime_ns bigint NOT NULL,
    PRIMARY KEY(run_id,partition_key,source_id,logical_name),
    FOREIGN KEY(run_id,partition_key) REFERENCES score.partition,
    FOREIGN KEY(run_id,partition_key,source_id) REFERENCES score.source,
    FOREIGN KEY(run_id,partition_key,source_id,digest) REFERENCES score.raw_record
);

CREATE TABLE score.commit_record (
    run_id uuid NOT NULL,
    partition_key text NOT NULL,
    source_id text NOT NULL,
    commit_id text NOT NULL,
    sequence bigint NOT NULL,
    parent_id text,
    parent_state text NOT NULL,
    manifest_digest text NOT NULL,
    request_digest text,
    dependency_digest text,
    PRIMARY KEY(run_id,partition_key,source_id,commit_id),
    FOREIGN KEY(run_id,partition_key) REFERENCES score.partition,
    FOREIGN KEY(run_id,partition_key,source_id) REFERENCES score.source,
    FOREIGN KEY(run_id,partition_key,source_id,manifest_digest) REFERENCES score.raw_record,
    UNIQUE(run_id,source_id,sequence),
    UNIQUE(run_id,partition_key,source_id,commit_id,sequence)
);

CREATE TABLE score.head (
    run_id uuid NOT NULL,
    partition_key text NOT NULL,
    source_id text NOT NULL,
    commit_id text NOT NULL,
    sequence bigint NOT NULL,
    PRIMARY KEY(run_id,partition_key,source_id),
    FOREIGN KEY(run_id,partition_key) REFERENCES score.partition,
    FOREIGN KEY(run_id,partition_key,source_id) REFERENCES score.source,
    FOREIGN KEY(run_id,partition_key,source_id,commit_id,sequence) REFERENCES score.commit_record(run_id,partition_key,source_id,commit_id,sequence)
);

CREATE TABLE score.observation (
    run_id uuid NOT NULL,
    partition_key text NOT NULL,
    source_id text NOT NULL,
    revision text NOT NULL,
    ordinal bigint NOT NULL,
    logical_name text NOT NULL,
    digest text NOT NULL,
    mtime_ns bigint NOT NULL,
    ctime_ns bigint NOT NULL,
    full_state text NOT NULL,
    writer_source text,
    source_account text,
    time_basis text NOT NULL,
    observed_at text,
    PRIMARY KEY(run_id,partition_key,source_id,revision,ordinal),
    FOREIGN KEY(run_id,partition_key) REFERENCES score.partition,
    FOREIGN KEY(run_id,partition_key,source_id) REFERENCES score.source,
    UNIQUE(run_id,source_id,revision,logical_name),
    CHECK((ordinal=0)=(logical_name='current')),
    FOREIGN KEY(run_id,partition_key,source_id,digest) REFERENCES score.raw_record
);

CREATE TABLE score.chart_score (
    run_id uuid NOT NULL,
    partition_key text NOT NULL,
    source_id text NOT NULL,
    digest text NOT NULL,
    ordinal bigint NOT NULL,
    operation text NOT NULL,
    song_no text,
    level bigint,
    high_score bigint,
    good_cnt bigint,
    ok_cnt bigint,
    ng_cnt bigint,
    combo_cnt bigint,
    stage_cnt bigint,
    clear_cnt bigint,
    full_combo_cnt bigint,
    dondaful_combo_cnt bigint,
    pound_cnt bigint,
    best_score_rank bigint,
    field_mask bigint NOT NULL,
    PRIMARY KEY(run_id,partition_key,source_id,digest,ordinal),
    FOREIGN KEY(run_id,partition_key) REFERENCES score.partition,
    FOREIGN KEY(run_id,partition_key,source_id) REFERENCES score.source,
    FOREIGN KEY(run_id,partition_key,source_id,digest) REFERENCES score.raw_record
);

CREATE TABLE score.field_value (
    run_id uuid NOT NULL,
    partition_key text NOT NULL,
    source_id text NOT NULL,
    digest text NOT NULL,
    path text NOT NULL,
    kind text NOT NULL,
    text_value text,
    integer_value bigint,
    float_value double precision,
    boolean_value boolean,
    PRIMARY KEY(run_id,partition_key,source_id,digest,path),
    FOREIGN KEY(run_id,partition_key) REFERENCES score.partition,
    FOREIGN KEY(run_id,partition_key,source_id) REFERENCES score.source,
    FOREIGN KEY(run_id,partition_key,source_id,digest) REFERENCES score.raw_record
);

CREATE TABLE score.merge_input (
    run_id uuid NOT NULL,
    partition_key text NOT NULL,
    source_id text NOT NULL,
    digest text NOT NULL,
    ordinal bigint NOT NULL,
    dependency_source text NOT NULL,
    PRIMARY KEY(run_id,partition_key,source_id,digest,ordinal),
    FOREIGN KEY(run_id,partition_key) REFERENCES score.partition,
    FOREIGN KEY(run_id,partition_key,source_id) REFERENCES score.source,
    FOREIGN KEY(run_id,partition_key,source_id,digest) REFERENCES score.raw_record
);

CREATE TABLE score.tombstone (
    run_id uuid NOT NULL,
    partition_key text NOT NULL,
    source_id text NOT NULL,
    commit_id text NOT NULL,
    logical_name text NOT NULL,
    PRIMARY KEY(run_id,partition_key,source_id,commit_id,logical_name),
    FOREIGN KEY(run_id,partition_key) REFERENCES score.partition,
    FOREIGN KEY(run_id,partition_key,source_id) REFERENCES score.source,
    FOREIGN KEY(run_id,partition_key,source_id,commit_id) REFERENCES score.commit_record
);

CREATE TABLE score.source_gap (
    run_id uuid NOT NULL,
    partition_key text NOT NULL,
    source_id text NOT NULL,
    issue text NOT NULL,
    reference text NOT NULL,
    detail text,
    PRIMARY KEY(run_id,partition_key,source_id,issue,reference),
    FOREIGN KEY(run_id,partition_key) REFERENCES score.partition,
    FOREIGN KEY(run_id,partition_key,source_id) REFERENCES score.source
);

CREATE TABLE score.deleted_bundle (
    run_id uuid NOT NULL,
    partition_key text NOT NULL,
    bundle text,
    source_id text,
    backup_key text,
    kind text NOT NULL,
    PRIMARY KEY(run_id,partition_key,bundle),
    FOREIGN KEY(run_id,partition_key) REFERENCES score.partition
);

CREATE TABLE score.deleted_file (
    run_id uuid NOT NULL,
    partition_key text NOT NULL,
    bundle text,
    logical_name text,
    digest text NOT NULL,
    original_bytes bytea NOT NULL,
    mtime_ns bigint,
    ctime_ns bigint,
    PRIMARY KEY(run_id,partition_key,bundle,logical_name),
    FOREIGN KEY(run_id,partition_key) REFERENCES score.partition,
    CHECK(encode(sha256(original_bytes),'hex')=digest),
    FOREIGN KEY(run_id,partition_key,bundle) REFERENCES score.deleted_bundle
);

CREATE TABLE score.document_node (
    run_id uuid NOT NULL,
    partition_key text NOT NULL,
    document_id text NOT NULL,
    path text NOT NULL,
    kind text NOT NULL,
    string_value text,
    numeric_text text,
    flag boolean,
    PRIMARY KEY(run_id,partition_key,document_id,path),
    FOREIGN KEY(run_id,partition_key) REFERENCES score.partition
);

CREATE TABLE score.export_line (
    run_id uuid NOT NULL,
    partition_key text NOT NULL,
    relation_name text,
    ordinal bigint,
    digest text NOT NULL,
    original_bytes bytea NOT NULL,
    PRIMARY KEY(run_id,partition_key,relation_name,ordinal),
    FOREIGN KEY(run_id,partition_key) REFERENCES score.partition,
    CHECK(encode(sha256(original_bytes),'hex')=digest)
);

CREATE TABLE score.public_score_tokens (
    run_id uuid NOT NULL,
    partition_key text NOT NULL,
    id numeric(20,0) NOT NULL,
    taiko_id varchar(25) NOT NULL,
    token_hash varchar(64) NOT NULL,
    token_mask varchar(32) NOT NULL,
    last_used_at timestamp,
    created_at timestamp NOT NULL,
    updated_at timestamp NOT NULL,
    PRIMARY KEY(run_id,partition_key,id),
    FOREIGN KEY(run_id,partition_key) REFERENCES score.partition,
    CHECK(id BETWEEN 0 AND 18446744073709551615),
    UNIQUE(run_id,taiko_id),
    UNIQUE(run_id,token_hash),
    UNIQUE(run_id,id)
);

CREATE TABLE score.taiko_hiroba_binding_operations (
    run_id uuid NOT NULL,
    partition_key text NOT NULL,
    operation_id varchar(32) NOT NULL,
    actor_user_id numeric(20,0) NOT NULL,
    actor_hash varchar(64) NOT NULL,
    grant_hash varchar(64) NOT NULL,
    intent_hash varchar(64) NOT NULL,
    source_ids_json_document text NOT NULL,
    credential_hash varchar(64) NOT NULL,
    outcome_hash varchar(64) NOT NULL,
    created_at timestamp NOT NULL,
    PRIMARY KEY(run_id,partition_key,operation_id),
    FOREIGN KEY(run_id,partition_key) REFERENCES score.partition,
    CHECK(actor_user_id BETWEEN 0 AND 18446744073709551615),
    UNIQUE(run_id,operation_id)
);

CREATE TABLE score.taiko_source_lifecycle (
    run_id uuid NOT NULL,
    partition_key text NOT NULL,
    operation_id varchar(32) NOT NULL,
    taiko_id varchar(18) NOT NULL,
    kind varchar(32) NOT NULL,
    actor_kind varchar(16) NOT NULL,
    actor_key varchar(191) NOT NULL,
    backup_key varchar(32) NOT NULL,
    source_commit_id varchar(32) NOT NULL,
    source_sequence numeric(20,0) NOT NULL,
    status varchar(16) NOT NULL,
    published_commit_id varchar(32),
    sql_backup_document text NOT NULL,
    sql_backup_sha256 varchar(64) NOT NULL,
    attempts bigint NOT NULL,
    last_attempt_at timestamp(3),
    created_at timestamp(3) NOT NULL,
    updated_at timestamp(3) NOT NULL,
    PRIMARY KEY(run_id,partition_key,operation_id),
    FOREIGN KEY(run_id,partition_key) REFERENCES score.partition,
    CHECK(source_sequence BETWEEN 0 AND 18446744073709551615),
    CHECK(attempts BETWEEN 0 AND 4294967295),
    UNIQUE(run_id,operation_id)
);

CREATE TABLE score.web_song_locks (
    run_id uuid NOT NULL,
    partition_key text NOT NULL,
    id numeric(20,0) NOT NULL,
    user_id numeric(20,0) NOT NULL,
    taiko_id varchar(25) NOT NULL,
    song_no int NOT NULL,
    level int NOT NULL,
    is_locked bigint NOT NULL,
    created_at timestamp NOT NULL,
    updated_at timestamp NOT NULL,
    PRIMARY KEY(run_id,partition_key,id),
    FOREIGN KEY(run_id,partition_key) REFERENCES score.partition,
    CHECK(id BETWEEN 0 AND 18446744073709551615),
    CHECK(user_id BETWEEN 0 AND 18446744073709551615),
    CHECK(is_locked BETWEEN 0 AND 1),
    UNIQUE(run_id,user_id,taiko_id,song_no,level),
    UNIQUE(run_id,id)
);

CREATE TABLE score.shard (
    run_id uuid NOT NULL,
    partition_key text NOT NULL,
    scope_key text,
    source_hash text NOT NULL,
    logical_hash text NOT NULL,
    table_count integer NOT NULL,
    PRIMARY KEY(run_id,partition_key,scope_key),
    FOREIGN KEY(run_id,partition_key) REFERENCES score.partition
);

CREATE TABLE score.shard_table (
    run_id uuid NOT NULL,
    partition_key text NOT NULL,
    scope_key text,
    name text,
    row_count bigint NOT NULL,
    PRIMARY KEY(run_id,partition_key,scope_key,name),
    FOREIGN KEY(run_id,partition_key) REFERENCES score.partition
);

CREATE TABLE score.evidence_watch (
    run_id uuid NOT NULL,
    partition_key text NOT NULL,
    scope_key text,
    source_rowid bigint NOT NULL,
    chart text NOT NULL,
    start_sequence bigint NOT NULL,
    PRIMARY KEY(run_id,partition_key,scope_key,chart),
    FOREIGN KEY(run_id,partition_key) REFERENCES score.partition,
    UNIQUE(run_id,scope_key,source_rowid),
    FOREIGN KEY(run_id,partition_key,scope_key) REFERENCES score.shard
);

CREATE TABLE score.evidence_receipt (
    run_id uuid NOT NULL,
    partition_key text NOT NULL,
    scope_key text,
    source_rowid bigint NOT NULL,
    publication text NOT NULL,
    sequence bigint NOT NULL,
    manifest_document text NOT NULL,
    meta_document text NOT NULL,
    checksum text NOT NULL,
    PRIMARY KEY(run_id,partition_key,scope_key,publication),
    FOREIGN KEY(run_id,partition_key) REFERENCES score.partition,
    UNIQUE(run_id,scope_key,source_rowid),
    FOREIGN KEY(run_id,partition_key,scope_key) REFERENCES score.shard
);

CREATE TABLE score.evidence_chart (
    run_id uuid NOT NULL,
    partition_key text NOT NULL,
    scope_key text,
    source_rowid bigint NOT NULL,
    publication text NOT NULL,
    chart text NOT NULL,
    rows_document text NOT NULL,
    checksum text NOT NULL,
    PRIMARY KEY(run_id,partition_key,scope_key,publication,chart),
    FOREIGN KEY(run_id,partition_key) REFERENCES score.partition,
    UNIQUE(run_id,scope_key,source_rowid),
    FOREIGN KEY(run_id,partition_key,scope_key) REFERENCES score.shard
);

GRANT SELECT,INSERT ON score.source,
    score.raw_record,
    score.material,
    score.commit_record,
    score.head,
    score.observation,
    score.chart_score,
    score.field_value,
    score.merge_input,
    score.tombstone,
    score.source_gap,
    score.deleted_bundle,
    score.deleted_file,
    score.document_node,
    score.export_line,
    score.public_score_tokens,
    score.taiko_hiroba_binding_operations,
    score.taiko_source_lifecycle,
    score.web_song_locks,
    score.shard,
    score.shard_table,
    score.evidence_watch,
    score.evidence_receipt,
    score.evidence_chart TO da2_score_loader;
