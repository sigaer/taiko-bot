"""The superseded-seal exclusion and its repair, on a disposable PostgreSQL.

Set DA2_SLIM_TEST_DSN to an administrative DSN of a throwaway cluster.  Each
test creates and drops its own databases; a cluster that holds ``taiko_da2``
is refused.  All data is synthetic (tests/da2/slim_legacy_fixture.py).
"""

import json
import os
from uuid import uuid4

import pytest

pytestmark = pytest.mark.skipif(
    not os.getenv("DA2_SLIM_TEST_DSN"),
    reason="requires a disposable PostgreSQL (DA2_SLIM_TEST_DSN)",
)

# The predicate as it ran at the 2026-12-18 cutover: the runtime's seal join
# without the visibility the runtime role got from the active_seal policy.
SHIPPED_SEAL_JOIN = """
 LEFT JOIN score.current_seal seal ON seal.run_id=s.run_id
   AND seal.partition_key=s.partition_key AND seal.source_id=s.source_id
"""
RUNTIME_HISTORY = "history/data_20261218_120000_000009.json"


@pytest.fixture
def database():
    import psycopg2

    dsn = os.environ["DA2_SLIM_TEST_DSN"]
    admin = psycopg2.connect(dsn)
    admin.autocommit = True
    made = []
    with admin.cursor() as cur:
        cur.execute("SELECT 1 FROM pg_database WHERE datname='taiko_da2'")
        if cur.fetchone() is not None:
            admin.close()
            raise RuntimeError("refusing a cluster that holds taiko_da2")

    def make():
        from da2.slim.install import install
        import slim_legacy_fixture as fixture

        name = "da2_slim_test_" + uuid4().hex[:12]
        with admin.cursor() as cur:
            cur.execute(f'CREATE DATABASE "{name}"')
        conn = psycopg2.connect(dsn, dbname=name)
        made.append((name, conn))
        run = str(uuid4())
        fixture.build(conn, run)
        install(conn)
        return conn, run

    try:
        yield make
    finally:
        for name, conn in made:
            conn.close()
            with admin.cursor() as cur:
                cur.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        admin.close()


def migrate_as_shipped(conn, run, monkeypatch):
    from da2.slim import migrate

    with monkeypatch.context() as patch:
        patch.setattr(migrate, "ACTIVE_SEAL_JOIN", SHIPPED_SEAL_JOIN)
        return migrate.migrate(conn, run)


def scores(cur, source_id):
    cur.execute(
        """SELECT c.song_id,c.course,cs.high_score FROM da2_slim.chart_score cs
           JOIN da2_slim.chart c ON c.id=cs.chart_id WHERE cs.source_id=%s
           ORDER BY c.song_id,c.course""",
        (source_id,),
    )
    return cur.fetchall()


def source(cur, source_id):
    cur.execute("SELECT kind,region,last_snapshot_key,extra FROM da2_slim.score_source WHERE id=%s",
                (source_id,))
    return cur.fetchone()


def legacy_snapshots(cur, source_id):
    cur.execute("SELECT count(*) FROM da2_slim.score_snapshot WHERE source_id=%s"
                " AND snapshot_key LIKE 'legacy-%%'", (source_id,))
    return cur.fetchone()[0]


def dump(conn):
    """Everything the slim model holds, without the repair's own marker."""
    with conn, conn.cursor() as cur:
        result = {}
        cur.execute("SELECT id,kind,region,last_snapshot_key,extra FROM da2_slim.score_source ORDER BY id")
        result["sources"] = cur.fetchall()
        cur.execute(
            """SELECT cs.source_id,c.song_id,c.course,c.side,to_jsonb(cs)-'source_id'-'chart_id'
               FROM da2_slim.chart_score cs JOIN da2_slim.chart c ON c.id=cs.chart_id
               ORDER BY 1,2,3,4"""
        )
        result["scores"] = cur.fetchall()
        cur.execute(
            """SELECT source_id,snapshot_key,kind,observed_at,payload #- '{origin,backfill}'
               FROM da2_slim.score_snapshot ORDER BY 1,2"""
        )
        result["snapshots"] = cur.fetchall()
        cur.execute("SELECT source_id,namespace,day,payload FROM score.daily_measurement ORDER BY 1,2,3")
        result["daily"] = cur.fetchall()
        return result


def runtime_rewrite(conn, source_id, score, *, then_delete=False):
    """What 0.48.5 does for an excluded source on its owner's next update."""
    from da2.slim import repository as slim
    import slim_legacy_fixture as fixture

    with conn, conn.cursor() as cur:
        cur.execute(
            "UPDATE da2_slim.score_source SET extra=extra-'excluded'-'exclusion_reason' WHERE id=%s",
            (source_id,),
        )
        slim.write_publication(
            cur, source_id, commit_id=uuid4().hex, sequence=0,
            current=fixture.document(source_id, score, extra_song=False),
            history={RUNTIME_HISTORY: {"_meta": {"full": True}, "songs": []}},
            active_history=[RUNTIME_HISTORY], writer_source="wahlap",
        )
        if then_delete:
            slim.write_publication(cur, source_id, commit_id=uuid4().hex, sequence=1, current=None)


def test_runtime_role_reads_through_a_superseded_seal(database):
    from da2.score_repo import ScoreRepository
    from da2.slim import legacy
    import slim_legacy_fixture as fixture

    conn, run = database()
    served = {fixture.ORDINARY, fixture.SEALED, *fixture.NATIVE}
    with conn, conn.cursor() as cur:
        # The administrative connection sees the superseded seals ...
        assert set(ScoreRepository.current_documents(cur, run)) == {fixture.ORDINARY, fixture.SEALED}
        # ... which the policy hides from the role the old runtime used.
        cur.execute("SET LOCAL ROLE da2_score_app")
        assert set(ScoreRepository.current_documents(cur, run)) == served
        assert set(legacy.current_documents(cur, run)) == served
        cur.execute("RESET ROLE")
        # The explicit rule gives the runtime's answer on any connection.
        assert set(legacy.current_documents(cur, run)) == served
        assert legacy.superseded_seal_sources(cur, run) == set(fixture.NATIVE)
        assert set(legacy.current_documents(cur, run, [fixture.SUPERSEDED, fixture.QUARANTINED])) \
            == {fixture.SUPERSEDED}


def test_backfill_restores_what_the_shipped_migration_excluded(database, monkeypatch):
    from da2.slim import legacy
    from da2.slim import repository as slim
    from da2.slim.backfill import backfill, survey
    import slim_legacy_fixture as fixture

    conn, run = database()
    shipped = migrate_as_shipped(conn, run, monkeypatch)
    assert shipped["sources"]["current"] == 2 and shipped["sources"]["excluded"] == 5
    with conn, conn.cursor() as cur:
        for source_id in fixture.NATIVE:
            assert slim.current_document(cur, source_id) is None
            assert source(cur, source_id)[3]["excluded"] is True
            assert legacy_snapshots(cur, source_id) == 0

    before = dump(conn)
    seen = survey(conn, run)
    assert seen["candidates"] == 3 and seen["repairable"]["modes"] == {"restore": 3}
    assert seen["still_excluded"]["reasons"] == {
        "repairable": 3, "partition_quarantined": 1, "managed_with_active_seal": 1,
    }
    dry = backfill(conn, run)
    assert dry["status"] == "rolled_back" and not dry["applied"]
    assert dry["candidates"] == 3 and dry["repaired"]["modes"] == {"restore": 3}
    assert dump(conn) == before

    done = backfill(conn, run, apply=True)
    assert done["status"] == "committed" and done["repaired"]["sources"] == 3
    assert done["repaired"]["history_baseline_suppressed"] == 3
    assert done["skipped_count"] == 0 and done["unmapped_count"] == 0
    assert done["still_excluded"]["reasons"] == {
        "partition_quarantined": 1, "managed_with_active_seal": 1,
    }
    with conn, conn.cursor() as cur:
        for offset, source_id in enumerate(fixture.NATIVE):
            score = 950000 + offset * 1000
            published = fixture.revision(source_id, "native")
            sealed = fixture.revision(source_id, "sealed")
            # The historical ID 900 resolved to song 2 through the alias.
            assert scores(cur, source_id) == [(1, 3, score - 100000), (1, 4, score),
                                              (2, 5, score - 50000)]
            kind, region, token, extra = source(cur, source_id)
            assert (kind, region, token) == ("real", "cn", f"legacy-observation:{published}:0")
            assert extra["current_present"] is True and "excluded" not in extra
            assert extra["profile"]["userid"] == source_id
            document = slim.current_document(cur, source_id)
            assert document["profile"]["userid"] == source_id and len(document["songs"]) == 3
            manifest = slim.manifest(cur, source_id)
            # Local sequence 0 continues after the recovered position 33.
            assert (manifest["commitId"], manifest["sequence"]) == (published, 34)
            assert manifest["previousCommitId"] == sealed
            names = {name for name in manifest["files"] if name.startswith("history/")}
            assert names == {
                "history/data_20261201_090000_000001.json",
                "history/data_20261202_090000_000002.json",
                "history/data_20261214_080000_000003.json",
            }
            cur.execute("SELECT payload FROM score.daily_measurement WHERE source_id=%s", (source_id,))
            payload = cur.fetchone()[0]
            assert payload["source"] == payload["bxx"]["source"] == token
            cur.execute(
                "SELECT payload->'origin'->'backfill'->>'mode' FROM da2_slim.score_snapshot"
                " WHERE source_id=%s AND snapshot_key=%s", (source_id, token))
            assert cur.fetchone() == ("restore",)
        assert set(slim.current_sources(cur)) == set(legacy.current_documents(cur, run))
        assert source(cur, fixture.QUARANTINED)[3]["excluded"] is True
        assert source(cur, fixture.ACTIVE_SEAL)[3]["excluded"] is True

    repaired = dump(conn)
    again = backfill(conn, run, apply=True)
    assert again["candidates"] == 0 and again["repaired"]["sources"] == 0
    assert dump(conn) == repaired


def test_backfill_equals_a_migration_with_the_corrected_rule(database, monkeypatch):
    from da2.slim import migrate
    from da2.slim.backfill import backfill

    conn, run = database()
    migrate_as_shipped(conn, run, monkeypatch)
    backfill(conn, run, apply=True)

    other, other_run = database()
    report = migrate.migrate(other, other_run)
    assert report["sources"]["current"] == 5 and report["sources"]["excluded"] == 2
    assert report["history_baseline_suppressed"] == 3

    def comparable(state, own_run):
        text = repr(state).replace(own_run, "RUN")
        return text

    repaired, corrected = dump(conn), dump(other)
    for part in ("sources", "scores", "snapshots", "daily"):
        assert comparable(repaired[part], run) == comparable(corrected[part], other_run), part


def test_readmitted_source_keeps_its_runtime_current(database, monkeypatch):
    from da2.slim import repository as slim
    from da2.slim.backfill import backfill
    import slim_legacy_fixture as fixture

    conn, run = database()
    migrate_as_shipped(conn, run, monkeypatch)
    runtime_rewrite(conn, fixture.READMITTED, 990000)
    runtime_rewrite(conn, fixture.REMOVED, 991000, then_delete=True)
    with conn, conn.cursor() as cur:
        cur.execute("INSERT INTO score.web_song_locks VALUES (%s,%s,1,4,1)", (run, fixture.READMITTED))
        live = (source(cur, fixture.READMITTED), scores(cur, fixture.READMITTED))
        removed = source(cur, fixture.REMOVED)
    assert live[1] == [(1, 3, 890000), (1, 4, 990000)]

    report = backfill(conn, run, apply=True)
    assert report["repaired"]["modes"] == {"restore": 1, "history_only": 1}
    assert report["skipped"] == [{"source_id": fixture.REMOVED, "reason": "deleted_after_cutover"}]
    assert report["repaired"]["locked_charts_replaced"] == 1
    detail = {item["source_id"]: item for item in report["sources"]}
    assert detail[fixture.READMITTED]["locked_charts_replaced"] == [{"song_id": 1, "course": 4}]
    with conn, conn.cursor() as cur:
        # The newer runtime state is untouched: rows, attributes and token.
        assert (source(cur, fixture.READMITTED), scores(cur, fixture.READMITTED)) == live
        assert legacy_snapshots(cur, fixture.READMITTED) == 6
        names = {name for name in slim.manifest(cur, fixture.READMITTED)["files"]
                 if name.startswith("history/")}
        assert names == {
            RUNTIME_HISTORY,
            "history/data_20261201_090000_000001.json",
            "history/data_20261202_090000_000002.json",
            "history/data_20261214_080000_000003.json",
        }
        # A source its owner deleted after the cutover is never brought back.
        assert source(cur, fixture.REMOVED) == removed and removed[3]["deleted"] is True
        assert scores(cur, fixture.REMOVED) == [] and legacy_snapshots(cur, fixture.REMOVED) == 0
        assert slim.current_document(cur, fixture.SUPERSEDED) is not None

    state = dump(conn)
    again = backfill(conn, run, apply=True)
    assert again["candidates"] == 1 and again["repaired"]["sources"] == 0
    assert again["skipped_count"] == 1
    assert dump(conn) == state


def test_selected_sources_only(database, monkeypatch):
    from da2.slim import repository as slim
    from da2.slim.backfill import backfill
    import slim_legacy_fixture as fixture

    conn, run = database()
    migrate_as_shipped(conn, run, monkeypatch)
    report = backfill(conn, run, apply=True, only=[fixture.SUPERSEDED, fixture.ORDINARY])
    assert report["candidates"] == 1 and report["repaired"]["sources"] == 1
    assert report["requested_without_candidate"] == [fixture.ORDINARY]
    assert report["still_excluded"]["reasons"] == {
        "repairable": 2, "partition_quarantined": 1, "managed_with_active_seal": 1,
    }
    with conn, conn.cursor() as cur:
        assert slim.current_document(cur, fixture.SUPERSEDED) is not None
        assert slim.current_document(cur, fixture.READMITTED) is None


def test_locked_chart_missing_from_the_runtime_current_is_put_back(database, monkeypatch):
    from da2.slim.backfill import backfill, restore_locked
    import slim_legacy_fixture as fixture

    conn, run = database()
    migrate_as_shipped(conn, run, monkeypatch)
    # The runtime rewrite dropped song 2 (historical ID 900) and changed song 1.
    runtime_rewrite(conn, fixture.READMITTED, 990000)
    with conn, conn.cursor() as cur:
        for values in ((run, 900, 5), (run, 1, 4), (str(uuid4()), 900, 5)):
            cur.execute("INSERT INTO score.web_song_locks VALUES (%s,%s,%s,%s,1)",
                        (values[0], fixture.READMITTED, values[1], values[2]))
        # Locks of a source the repair restores in full change nothing.
        cur.execute("INSERT INTO score.web_song_locks VALUES (%s,%s,1,4,1)", (run, fixture.SUPERSEDED))
        token = source(cur, fixture.READMITTED)[2]
    assert backfill(conn, run, apply=True)["repaired"]["locked_charts_replaced"] == 2

    before = dump(conn)
    dry = restore_locked(conn, run)
    assert dry["status"] == "rolled_back" and dry["restored_count"] == 1
    assert dump(conn) == before

    done = restore_locked(conn, run, apply=True)
    assert done["sources"] == 1 and done["skipped"] == []
    assert done["restored"] == [{"source_id": fixture.READMITTED, "song_id": 2, "course": 5}]
    # A locked chart the live current still holds keeps its live value.
    assert done["kept_different"] == [{"source_id": fixture.READMITTED, "song_id": 1, "course": 4}]
    with conn, conn.cursor() as cur:
        assert scores(cur, fixture.READMITTED) == [(1, 3, 890000), (1, 4, 990000), (2, 5, 901000)]
        assert source(cur, fixture.READMITTED)[2] == token
        assert scores(cur, fixture.SUPERSEDED) == before_scores(before, fixture.SUPERSEDED)

    again = restore_locked(conn, run, apply=True)
    assert again["restored_count"] == 0 and again["kept_different_count"] == 1


def before_scores(state, source_id):
    return [(song, course, row["high_score"]) for sid, song, course, _, row in state["scores"]
            if sid == source_id]


def test_commits_of_a_readmitted_source_follow_the_restored_head(database, monkeypatch):
    from hashlib import sha256

    from da2.slim import repository as slim
    from da2.slim.backfill import backfill, rebase_runtime
    import slim_legacy_fixture as fixture

    conn, run = database()
    migrate_as_shipped(conn, run, monkeypatch)
    first, second = uuid4().hex, uuid4().hex
    adoption = sha256(("slim-adopt/" + fixture.READMITTED).encode()).hexdigest()[:32]
    with conn, conn.cursor() as cur:
        for source_id in (fixture.READMITTED, fixture.REMOVED):
            cur.execute("UPDATE da2_slim.score_source SET extra=extra-'excluded'-'exclusion_reason'"
                        " WHERE id=%s", (source_id,))
        # The runtime adopts a source without a manifest at sequence 0.
        slim.write_publication(
            cur, fixture.READMITTED, commit_id=first, sequence=1, parent=adoption,
            current=fixture.document(fixture.READMITTED, 990000),
            history={RUNTIME_HISTORY: {"_meta": {"full": True}, "songs": []}},
            active_history=[RUNTIME_HISTORY])
        later = "history/data_20261218_130000_000010.json"
        slim.write_publication(
            cur, fixture.READMITTED, commit_id=second, sequence=2, parent=first,
            current=fixture.document(fixture.READMITTED, 991000),
            history={later: {"_meta": {"full": False}, "songs": []}},
            active_history=[RUNTIME_HISTORY, later],
            expected_base=f"runtime:{first}:current")
        # A chain that does not start from the adoption parent is left alone.
        slim.write_publication(cur, fixture.REMOVED, commit_id=uuid4().hex, sequence=1,
                               parent="f" * 32, current=fixture.document(fixture.REMOVED, 992000))
    backfill(conn, run, apply=True)
    with conn, conn.cursor() as cur:
        runtime = slim.manifest(cur, fixture.READMITTED)
        live = scores(cur, fixture.READMITTED)
    assert (runtime["sequence"], runtime["commitId"]) == (2, second)

    before = dump(conn)
    assert rebase_runtime(conn, run)["rebased_count"] == 1
    assert dump(conn) == before

    done = rebase_runtime(conn, run, apply=True)
    head = fixture.revision(fixture.READMITTED, "native")
    assert done["skipped"] == [{"source_id": fixture.REMOVED, "reason": "not_an_adoption_chain"}]
    assert [(item["source_id"], item["legacy_head"], item["legacy_sequence"], item["sequence"],
             item["commits"]) for item in done["rebased"]] == [(fixture.READMITTED, head, 34, 36, 2)]
    with conn, conn.cursor() as cur:
        manifest = slim.manifest(cur, fixture.READMITTED)
        # The legacy head was 34; the two runtime commits are now 35 and 36.
        assert (manifest["sequence"], manifest["commitId"], manifest["previousCommitId"]) \
            == (36, second, first)
        assert manifest["files"] == runtime["files"]
        assert manifest["lastSnapshotKey"] == runtime["lastSnapshotKey"]
        earlier = slim.receipt(cur, fixture.READMITTED, first)
        assert (earlier["sequence"], earlier["previousCommitId"]) == (35, head)
        assert scores(cur, fixture.READMITTED) == live
        assert slim.manifest(cur, fixture.SUPERSEDED)["sequence"] == 34

    again = rebase_runtime(conn, run, apply=True)
    assert again["rebased_count"] == 0
    assert {"source_id": fixture.READMITTED, "reason": "already_follows_legacy_head"} in again["skipped"]


def test_every_object_of_a_manifest_reads_back_by_its_hash(database):
    from hashlib import sha256

    from da2.slim import migrate
    from da2.slim import repository as slim
    import slim_legacy_fixture as fixture

    conn, run = database()
    migrate.migrate(conn, run)
    with conn, conn.cursor() as cur:
        cur.execute("SELECT 1 FROM pg_indexes WHERE schemaname='da2_slim'"
                    " AND indexname='score_snapshot_content_idx'")
        assert cur.fetchone() == (1,)
        for source_id in (fixture.ORDINARY, fixture.SEALED, fixture.SUPERSEDED):
            manifest = slim.manifest(cur, source_id)
            assert "current" in manifest["files"]
            for name, reference in manifest["files"].items():
                # The Bot and the Viewer verify every object against its
                # reference, so the stored bytes must hash to it.
                raw = slim.read_object(cur, source_id, reference["sha256"])
                assert sha256(raw).hexdigest() == reference["sha256"], (source_id, name)
                assert len(raw) == reference["bytes"]
                document = slim.document_by_digest(cur, source_id, reference["sha256"])
                assert isinstance(document, dict) and "songs" in document, (source_id, name)
                assert json.loads(raw) == document
            raw = slim.read_object(cur, source_id, manifest["files"]["current"]["sha256"])
            assert raw == slim.canonical_bytes(slim.current_document(cur, source_id))
            with pytest.raises(FileNotFoundError):
                slim.read_object(cur, source_id, "0" * 64)
            with pytest.raises(FileNotFoundError):
                slim.document_by_digest(cur, source_id, "0" * 64)
        # Another source's observation is never served.
        other = slim.manifest(cur, fixture.SUPERSEDED)
        name = next(key for key in other["files"] if key.startswith("history/"))
        with pytest.raises(FileNotFoundError):
            slim.read_object(cur, fixture.ORDINARY, other["files"][name]["sha256"])


def _tool(name):
    from importlib.util import module_from_spec, spec_from_file_location
    from pathlib import Path

    path = Path(__file__).resolve().parents[2] / "maintenance/da2/production" / name
    spec = spec_from_file_location(path.stem, path)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _unverifiable(cur, source_ids):
    """References of earlier publications and history files that do not verify."""
    from hashlib import sha256

    from da2.slim import repository as slim

    failed = []
    for source_id in source_ids:
        manifest = slim.manifest(cur, source_id)
        references = {name: ref for name, ref in manifest["files"].items() if name != "current"}
        cur.execute(
            "SELECT DISTINCT payload->'origin'->>'commit_id' FROM da2_slim.score_snapshot"
            " WHERE source_id=%s AND payload->'origin'->>'logical_name'='current'", (source_id,))
        for (commit,) in cur.fetchall():
            if commit and commit != manifest["commitId"]:
                references["current@" + commit] = slim.receipt(cur, source_id, commit)["files"]["current"]
        for name, reference in references.items():
            raw = slim.read_object(cur, source_id, reference["sha256"])
            if len(raw) != reference["bytes"] or sha256(raw).hexdigest() != reference["sha256"]:
                failed.append((source_id, name))
    return failed


def test_observations_stamped_with_the_original_file_digest_are_restamped(database):
    from da2.slim import migrate
    from da2.slim import repository as slim
    import slim_legacy_fixture as fixture

    tool = _tool("content_hashes.py")
    conn, run = database()
    migrate.migrate(conn, run)
    sources = (fixture.ORDINARY, fixture.SEALED, *fixture.NATIVE)
    with conn, conn.cursor() as cur:
        assert _unverifiable(cur, sources) == []
        # As the 2026-12-18 cutover stored them: the digest of the original file.
        cur.execute(
            """UPDATE da2_slim.score_snapshot
               SET payload=jsonb_set(jsonb_set(payload,'{origin,content_sha256}',
                     payload->'origin'->'source_digest'),
                   '{origin,content_bytes}',payload->'origin'->'source_bytes')
               WHERE snapshot_key LIKE 'legacy-observation:%'""")
        shipped = cur.rowcount
        broken = _unverifiable(cur, sources)
        tokens = {source_id: slim.manifest(cur, source_id)["lastSnapshotKey"] for source_id in sources}
        documents = {source_id: slim.current_document(cur, source_id) for source_id in sources}
    # Every managed source has an unreadable history file.
    # ORDINARY 2, SEALED 1, and 4 for each of the three native sources.
    assert shipped == 15 and {source for source, _ in broken} == {fixture.ORDINARY, *fixture.NATIVE}

    dry = tool.restamp(conn, run)
    assert not dry["applied"] and dry["sources"] == 5
    assert {item["kind"]: item["stale"] for item in dry["before"]} == {
        "legacy-history": 0, "legacy-observation": 15}
    with conn, conn.cursor() as cur:
        assert _unverifiable(cur, sources) == broken

    done = tool.restamp(conn, run, apply=True, batch=2)
    assert done["applied"] and done["updated"] == 15
    assert all(item["stale"] == 0 for item in done["after"])
    with conn, conn.cursor() as cur:
        assert _unverifiable(cur, sources) == []
        for source_id in sources:
            assert slim.manifest(cur, source_id)["lastSnapshotKey"] == tokens[source_id]
            assert slim.current_document(cur, source_id) == documents[source_id]
        cur.execute("SELECT count(*) FROM da2_slim.score_snapshot WHERE snapshot_key LIKE"
                    " 'legacy-observation:%' AND payload->'origin'->>'source_digest' IS NOT NULL")
        assert cur.fetchone() == (15,)

    again = tool.restamp(conn, run, apply=True)
    assert again["sources"] == 0 and again["updated"] == 0
