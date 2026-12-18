CREATE TABLE catalog.release (
 run_id uuid PRIMARY KEY REFERENCES catalog.migration_run,
 revision text NOT NULL,created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE catalog.dataset (
 run_id uuid REFERENCES catalog.release, name text, digest text NOT NULL,
 byte_size bigint NOT NULL, row_count integer NOT NULL, original_bytes bytea NOT NULL,
 PRIMARY KEY(run_id,name),
 CHECK(octet_length(original_bytes)=byte_size AND encode(sha256(original_bytes),'hex')=digest)
);
CREATE TABLE catalog.item (
 run_id uuid,name text,ordinal integer,external_key text, song_id text, level text,
 attributes jsonb NOT NULL,PRIMARY KEY(run_id,name,ordinal),
 FOREIGN KEY(run_id,name) REFERENCES catalog.dataset
);
CREATE INDEX item_by_song ON catalog.item(run_id,name,song_id,level);
CREATE TABLE catalog.song_alias(
 run_id uuid REFERENCES catalog.release,legacy_id bigint,current_id bigint NOT NULL,
 PRIMARY KEY(run_id,legacy_id),CHECK(current_id<>legacy_id)
);
GRANT SELECT,INSERT ON catalog.release,catalog.dataset,catalog.item,catalog.song_alias TO da2_catalog_loader;
GRANT SELECT ON catalog.migration_run,catalog.release,catalog.item,catalog.song_alias TO da2_catalog_app;
GRANT SELECT(run_id,name,digest,byte_size,row_count) ON catalog.dataset TO da2_catalog_app;
