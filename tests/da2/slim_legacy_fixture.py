"""A synthetic pre-cutover catalog/score database for da2.slim tests.

Only the columns the slim migration and repair read are created.  Names,
keys and the ``active_seal`` policy follow the production definitions in
da2/sql/score*.sql and maintenance/da2/production/{wahlap,history_cursor}.sql.
Every identity and score below is invented.
"""

from __future__ import annotations

import json
from hashlib import sha256

ROLES = ("da2_score_owner", "da2_score_app", "da2_catalog_app",
         "da2_catalog_loader", "da2_catalog_owner")

DDL = """
CREATE SCHEMA catalog; CREATE SCHEMA score; CREATE SCHEMA principal; CREATE SCHEMA identity;

-- The only shared-catalog table the slim catalog writer touches (da2/catalog_store.py).
CREATE SCHEMA da2_catalog;
CREATE TABLE da2_catalog.chart_constant(chart_id bigint PRIMARY KEY, sub_constant_1 numeric,
  main_constant numeric, sub_constant_2 numeric, stamina numeric, handspeed numeric,
  burst numeric, complex numeric, rhythm numeric);

CREATE TABLE catalog.release(run_id uuid PRIMARY KEY, revision text NOT NULL);
CREATE TABLE catalog.dataset(run_id uuid, name text, original_bytes bytea NOT NULL,
  PRIMARY KEY(run_id,name));
CREATE TABLE catalog.item(run_id uuid, name text, ordinal integer, attributes jsonb NOT NULL,
  PRIMARY KEY(run_id,name,ordinal));
CREATE TABLE catalog.song_alias(run_id uuid, legacy_id bigint, current_id bigint NOT NULL,
  PRIMARY KEY(run_id,legacy_id));

CREATE TABLE principal.bind(run_id uuid, qq text, id text, source text, is_current integer);
CREATE TABLE identity.web_taiko_bindings(run_id uuid, taiko_id text, source text);
CREATE TABLE identity.taiko_manual_accounts(taiko_id text);

CREATE TABLE score.partition(run_id uuid, partition_key text, status text NOT NULL,
  PRIMARY KEY(run_id,partition_key));
CREATE TABLE score.source(run_id uuid, partition_key text, source_id text, kind text NOT NULL,
  current_present boolean NOT NULL, PRIMARY KEY(run_id,partition_key,source_id),
  UNIQUE(run_id,source_id));
CREATE TABLE score.raw_record(run_id uuid, partition_key text, source_id text, digest text,
  byte_size bigint NOT NULL, original_bytes bytea NOT NULL,
  PRIMARY KEY(run_id,partition_key,source_id,digest));
CREATE TABLE score.material(run_id uuid, partition_key text, source_id text, logical_name text,
  digest text NOT NULL);
CREATE TABLE score.observation(run_id uuid, partition_key text, source_id text, revision text,
  ordinal bigint, logical_name text NOT NULL, digest text NOT NULL, mtime_ns bigint NOT NULL,
  ctime_ns bigint NOT NULL, full_state text NOT NULL, writer_source text, source_account text,
  time_basis text NOT NULL, observed_at text,
  PRIMARY KEY(run_id,partition_key,source_id,revision,ordinal),
  UNIQUE(run_id,source_id,revision,logical_name));
CREATE TABLE score.commit_record(run_id uuid, partition_key text, source_id text, commit_id text,
  sequence bigint NOT NULL, parent_id text, request_digest text, dependency_digest text,
  PRIMARY KEY(run_id,partition_key,source_id,commit_id));
CREATE TABLE score.head(run_id uuid, partition_key text, source_id text, commit_id text NOT NULL,
  sequence bigint NOT NULL, PRIMARY KEY(run_id,partition_key,source_id));
CREATE TABLE score.current_seal(run_id uuid, partition_key text, source_id text NOT NULL,
  revision text NOT NULL, digest text NOT NULL, origin text NOT NULL,
  PRIMARY KEY(run_id,partition_key));
CREATE TABLE score.native_origin(run_id uuid, partition_key text, source_id text NOT NULL,
  baseline_digest text, admitted_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY(run_id,partition_key), UNIQUE(run_id,source_id));
CREATE TABLE score.tombstone(run_id uuid, partition_key text, source_id text, commit_id text,
  logical_name text, PRIMARY KEY(run_id,partition_key,source_id,commit_id,logical_name));
CREATE TABLE score.history_recovery(run_id uuid, partition_key text, source_id text,
  baseline_digest text NOT NULL, files integer NOT NULL, gaps integer NOT NULL,
  version text NOT NULL, verified_at timestamptz NOT NULL DEFAULT now(),
  prior_sequence bigint, prior_version text, prior_parent text, matches_current boolean NOT NULL,
  PRIMARY KEY(run_id,partition_key,source_id));
CREATE TABLE score.history_snapshot(run_id uuid, partition_key text, source_id text,
  ordinal integer, logical_name text NOT NULL, sort_time timestamp NOT NULL,
  time_basis text NOT NULL, mtime_ns bigint NOT NULL, ctime_ns bigint NOT NULL,
  observed_at timestamp, writer_source text, kind text NOT NULL, digest text NOT NULL,
  byte_size integer NOT NULL, payload json NOT NULL,
  PRIMARY KEY(run_id,partition_key,source_id,ordinal),
  UNIQUE(run_id,partition_key,source_id,logical_name));
CREATE TABLE score.document_key(document_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  run_id uuid, partition_key text, source_id text, digest text,
  UNIQUE(run_id,partition_key,source_id,digest));
CREATE TABLE score.chart_score_compact(document_id bigint, ordinal bigint);
CREATE TABLE score.field_value_compact(document_id bigint, path text);
CREATE TABLE score.deleted_bundle(bundle text, source_id text);
CREATE TABLE score.deleted_file(bundle text, logical_name text);
CREATE TABLE score.source_gap(run_id uuid, partition_key text, source_id text, issue text);
CREATE TABLE score.daily_measurement(run_id uuid, partition_key text, source_id text,
  namespace text, day date, payload jsonb NOT NULL,
  PRIMARY KEY(run_id,partition_key,source_id,namespace,day));
CREATE TABLE score.web_song_locks(run_id uuid, taiko_id varchar(25) NOT NULL,
  song_no int NOT NULL, level int NOT NULL, is_locked bigint NOT NULL);

CREATE VIEW score.business_revision AS
 SELECT c.run_id,c.partition_key,c.source_id,c.commit_id,
   c.sequence+CASE WHEN r.version IS NULL THEN 0 ELSE coalesce(r.prior_sequence,0)+1 END AS sequence,
   CASE WHEN c.sequence=0 AND c.parent_id IS NULL THEN coalesce(r.prior_version,left(r.version,32))
        ELSE c.parent_id END AS parent_id,c.request_digest,c.dependency_digest
 FROM score.commit_record c LEFT JOIN score.native_origin n USING(run_id,partition_key,source_id)
 LEFT JOIN score.history_recovery r ON (r.run_id,r.partition_key,r.source_id,r.baseline_digest)=
   (n.run_id,n.partition_key,n.source_id,n.baseline_digest);

-- The runtime role reads seals through this policy; an owner or superuser does not.
GRANT USAGE ON SCHEMA score TO da2_score_app;
GRANT SELECT ON ALL TABLES IN SCHEMA score TO da2_score_app;
ALTER TABLE score.current_seal ENABLE ROW LEVEL SECURITY;
CREATE POLICY runtime ON score.current_seal FOR SELECT TO da2_score_app USING (true);
CREATE POLICY active_seal ON score.current_seal AS RESTRICTIVE FOR SELECT TO da2_score_app
 USING(NOT EXISTS (SELECT FROM score.native_origin n WHERE n.run_id=current_seal.run_id
  AND n.partition_key=current_seal.partition_key AND n.source_id=current_seal.source_id
  AND n.baseline_digest=current_seal.digest));
"""

SONGS = [
    {"id": 1, "song_name": "试验曲一", "song_name_jp": "テスト一", "type": "流行音乐",
     "level_1": 2, "level_2": 4, "level_3": 6, "level_4": 8, "level_5": "-",
     "max_combo": [100, 200, 300, 400, None]},
    {"id": 2, "song_name": "试验曲二", "song_name_jp": "テスト二", "type": "游戏音乐",
     "level_1": 3, "level_2": 5, "level_3": 7, "level_4": 9, "level_5": 10,
     "max_combo": [150, 250, 350, 450, 765]},
]
ALIASES = {900: 2}

# Roles in the scenario, by synthetic source id.
ORDINARY = "100001"          # managed from the start, never sealed
SEALED = "100002"            # current_only with its active seal
SUPERSEDED = "100003"        # sealed baseline, then a native publication
READMITTED = "100004"        # as SUPERSEDED; later rewritten by the new runtime
REMOVED = "100005"           # as SUPERSEDED; later deleted in the new runtime
QUARANTINED = "100006"       # withheld manifest identity, never readable
ACTIVE_SEAL = "100007"       # managed head next to a seal nothing superseded
NATIVE = (SUPERSEDED, READMITTED, REMOVED)


def key(source_id):
    return "score/" + sha256(source_id.encode()).hexdigest()


def revision(source_id, label):
    return sha256(f"{source_id}/{label}".encode()).hexdigest()[:32]


def document(source_id, score, *, extra_song=True):
    songs = [
        {"song_no": 1, "level": 4, "high_score": score, "good_cnt": 380, "ok_cnt": 15,
         "ng_cnt": 5, "combo_cnt": 210, "pound_cnt": 33, "best_score_rank": 6,
         "stage_cnt": 12, "clear_cnt": 9, "full_combo_cnt": 0, "dondaful_combo_cnt": 0,
         "highscore_datetime": "2026-12-10 20:15:00", "option_flg": [0, 0, 1]},
        {"song_no": 1, "level": 3, "high_score": score - 100000, "good_cnt": 290,
         "ok_cnt": 8, "ng_cnt": 2, "stage_cnt": 3, "clear_cnt": 3},
    ]
    if extra_song:
        # A historical ID that must resolve through the catalog alias.
        songs.append({"song_no": 900, "level": 5, "high_score": score - 50000,
                      "good_cnt": 700, "ok_cnt": 60, "ng_cnt": 5, "stage_cnt": 40,
                      "clear_cnt": 21, "full_combo_cnt": 1})
    return {
        "_meta": {"source": "wahlap", "full": True, "source_account": source_id},
        "profile": {"userid": source_id, "name": "合成玩家" + source_id[-2:]},
        "achievement": {"count": 3},
        "songs": songs,
    }


def _raw(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


class Builder:
    def __init__(self, cur, run):
        self.cur, self.run = cur, run
        self.digests = {}

    def source(self, source_id, kind, *, status="verified", present=True):
        self.cur.execute(
            "INSERT INTO score.partition VALUES (%s,%s,%s) ON CONFLICT DO NOTHING",
            (self.run, key(source_id), status),
        )
        self.cur.execute("INSERT INTO score.source VALUES (%s,%s,%s,%s,%s)",
                         (self.run, key(source_id), source_id, kind, present))

    def observe(self, source_id, rev, ordinal, name, value, *, state="full"):
        raw = _raw(value)
        digest = sha256(raw).hexdigest()
        scope = (self.run, key(source_id), source_id)
        self.cur.execute(
            "INSERT INTO score.raw_record VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
            (*scope, digest, len(raw), raw),
        )
        stamp = 1_765_000_000_000_000_000 + ordinal
        self.cur.execute(
            """INSERT INTO score.observation VALUES
               (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'wahlap',%s,'metadata','2026-12-14T08:00:00+08:00')""",
            (*scope, rev, ordinal, name, digest, stamp, stamp, state, source_id),
        )
        if name == "current":
            self.cur.execute(
                """INSERT INTO score.document_key(run_id,partition_key,source_id,digest)
                   VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
                (*scope, digest),
            )
            self.digests[(source_id, rev)] = digest
        return digest

    def head(self, source_id, commit, sequence=0, parent=None):
        scope = (self.run, key(source_id), source_id)
        self.cur.execute("INSERT INTO score.commit_record VALUES (%s,%s,%s,%s,%s,%s,%s,NULL)",
                         (*scope, commit, sequence, parent, "req-" + commit[:8]))
        self.cur.execute(
            """INSERT INTO score.head VALUES (%s,%s,%s,%s,%s)
               ON CONFLICT (run_id,partition_key,source_id)
               DO UPDATE SET commit_id=EXCLUDED.commit_id,sequence=EXCLUDED.sequence""",
            (*scope, commit, sequence),
        )

    def seal(self, source_id, rev, digest, origin="managed_current_only"):
        self.cur.execute("INSERT INTO score.current_seal VALUES (%s,%s,%s,%s,%s,%s)",
                         (self.run, key(source_id), source_id, rev, digest, origin))

    def recovered_history(self, source_id, baseline, rev, names):
        scope = (self.run, key(source_id), source_id)
        self.cur.execute(
            """INSERT INTO score.history_recovery(run_id,partition_key,source_id,baseline_digest,
                 files,gaps,version,verified_at,prior_sequence,prior_version,prior_parent,
                 matches_current)
               VALUES (%s,%s,%s,%s,%s,0,%s,'2026-12-13T00:00:00+00',33,%s,%s,true)""",
            (*scope, baseline, len(names), rev + "-recovered", rev, revision(source_id, "parent")),
        )
        for ordinal, name in enumerate(names, 1):
            payload = {"_meta": {"full": ordinal == 1}, "songs": [
                {"song_no": 1, "level": 4, "high_score": 700000 + ordinal}]}
            text = json.dumps(payload)
            self.cur.execute(
                """INSERT INTO score.history_snapshot VALUES
                   (%s,%s,%s,%s,%s,%s,'filename',%s,%s,NULL,'wahlap',%s,%s,%s,%s::json)""",
                (*scope, ordinal, name, f"2026-12-0{ordinal} 09:00:00", ordinal, ordinal,
                 "full" if ordinal == 1 else "delta", sha256(text.encode()).hexdigest(),
                 len(text.encode()), text),
            )

    def native(self, source_id, score):
        """A recovered current_only baseline followed by one native publication."""
        sealed, published = revision(source_id, "sealed"), revision(source_id, "native")
        self.source(source_id, "current_only")
        baseline = self.observe(source_id, sealed, 0, "current", document(source_id, score - 5000))
        self.seal(source_id, sealed, baseline)
        self.recovered_history(source_id, baseline, sealed, [
            "history/data_20261201_090000_000001.json",
            "history/data_20261202_090000_000002.json",
        ])
        # score.admit_wahlap: record the baseline, then the source is managed.
        self.cur.execute(
            "INSERT INTO score.native_origin VALUES (%s,%s,%s,%s,'2026-12-14T00:00:00+00')",
            (self.run, key(source_id), source_id, baseline))
        self.cur.execute(
            "UPDATE score.source SET kind='managed' WHERE run_id=%s AND source_id=%s",
            (self.run, source_id))
        self.head(source_id, published)
        digest = self.observe(source_id, published, 0, "current", document(source_id, score))
        self.observe(source_id, published, 1, "history/data_20261214_080000_000003.json",
                     {"_meta": {"full": False}, "songs": [
                         {"song_no": 1, "level": 4, "high_score": score}]}, state="delta")
        self.observe(
            source_id, published, 2,
            f"history/data_20261213_000000_legacy-baseline_{baseline[:16]}.json",
            {"_meta": {"full": True, "baseline_original_sha256": baseline},
             "songs": document(source_id, score - 5000)["songs"]},
        )
        self.cur.execute(
            "INSERT INTO score.daily_measurement VALUES (%s,%s,%s,'rating','2026-12-14',%s)",
            (self.run, key(source_id), source_id,
             json.dumps({"source": digest, "bxx": {"source": digest}, "rating": 12.5})),
        )
        return digest


def roles(cur):
    for role in ROLES:
        cur.execute("SELECT 1 FROM pg_roles WHERE rolname=%s", (role,))
        if cur.fetchone() is None:
            cur.execute(f"CREATE ROLE {role} NOLOGIN NOINHERIT")


def build(conn, run):
    """Create the old schemas and the seven-source scenario; returns the Builder."""
    with conn, conn.cursor() as cur:
        roles(cur)
        cur.execute(DDL)
        cur.execute("INSERT INTO catalog.release VALUES (%s,'sha256:fixture')", (run,))
        for name in ("song_data.json", "song_data_raw.json"):
            for ordinal, song in enumerate(SONGS):
                cur.execute("INSERT INTO catalog.item VALUES (%s,%s,%s,%s)",
                            (run, name, ordinal, json.dumps(song, ensure_ascii=False)))
        for legacy, current in ALIASES.items():
            cur.execute("INSERT INTO catalog.song_alias VALUES (%s,%s,%s)", (run, legacy, current))
        for source_id in (ORDINARY, SEALED, *NATIVE, ACTIVE_SEAL):
            cur.execute("INSERT INTO principal.bind VALUES (%s,%s,%s,'wahlap',1)",
                        (run, "onebot_v11:" + source_id, source_id))
        builder = Builder(cur, run)

        builder.source(ORDINARY, "managed")
        commit = revision(ORDINARY, "native")
        builder.head(ORDINARY, commit, 4, revision(ORDINARY, "parent"))
        builder.observe(ORDINARY, commit, 0, "current", document(ORDINARY, 910000))
        builder.observe(ORDINARY, commit, 1, "history/data_20261210_080000_000001.json",
                        {"_meta": {"full": True}, "songs": document(ORDINARY, 900000)["songs"]})

        builder.source(SEALED, "current_only")
        sealed = revision(SEALED, "sealed")
        builder.seal(SEALED, sealed,
                     builder.observe(SEALED, sealed, 0, "current", document(SEALED, 820000)),
                     origin="headless")

        for offset, source_id in enumerate(NATIVE):
            builder.native(source_id, 950000 + offset * 1000)

        builder.source(QUARANTINED, "manifest", status="quarantined", present=False)

        # A seal no native admission recorded stays authoritative: the old
        # runtime refused this source too, so it must remain excluded.
        builder.source(ACTIVE_SEAL, "managed")
        commit = revision(ACTIVE_SEAL, "native")
        builder.head(ACTIVE_SEAL, commit)
        builder.observe(ACTIVE_SEAL, commit, 0, "current", document(ACTIVE_SEAL, 880000))
        sealed = revision(ACTIVE_SEAL, "sealed")
        builder.seal(ACTIVE_SEAL, sealed,
                     builder.observe(ACTIVE_SEAL, sealed, 0, "current",
                                     document(ACTIVE_SEAL, 870000)))
        return builder
