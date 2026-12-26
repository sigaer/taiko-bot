"""Publication parity under real score leases in a disposable PostgreSQL lab."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import os
from uuid import uuid4

import pytest

from test_runtime_score import ID, canonical, example, isolated, sparse  # noqa: F401
from test_slim_backfill import database  # noqa: F401

pytestmark = pytest.mark.skipif(not os.getenv("DA2_TEST_SOCKET"), reason="private DA2 test cluster required")


def _catalog(*, aliases=False):
    from da2.db import laboratory
    from da2.slim.catalog import upsert

    # Keep the original v2 chart and its constant when introducing a new ID.
    constants = ("id,title,difficulty,totalNotes,sub_constant_1,main_constant,sub_constant_2,"
                 "stamina,handspeed,burst,complex,rhythm\n"
                 "10,Test,hard,50,4.0,4.5,5.0,4.1,4.2,4.3,4.4,4.5\n")
    rows = [dict(id=10, song_name="Test", level_3=4, level_4=7, legacy_ids=[20] if aliases else [],
                 max_combo=[0, 0, 50], ourtaiko_difficulties=[
                     dict(difficulty=3, level=4, side=side) for side in ("p1", "p2")]),
            dict(id=30, song_name="New", level_3=7)]
    with laboratory() as conn, conn, conn.cursor() as cur:
        upsert(cur, rows, raw_songs=rows, aliases={20: 10} if aliases else {}, constants=constants)


def _publish(root, body, manual):
    from taiko_bot.runtime.player.center.userdata_storage import save_userdata
    from taiko_bot.services.sync_dispatch_server import write_local_snapshot
    from taiko_store import PublicationStore

    if manual:
        with PublicationStore(root, ID).exclusive() as store:
            write_local_snapshot(ID, body, publication_store=store)
    else:
        save_userdata(ID, body, source="wahlap")


def test_repeated_pull_after_catalog_expansion_keeps_the_original_parent(isolated):
    from taiko_store import PublicationStore
    from taiko_store.reader import read_current_json

    body = sparse(820000)
    # The digest's diagnostic list of unmapped rows is truncated at 50.
    body["songs"].extend(dict(song_no=n, level=3, high_score=920000, stage_cnt=1)
                         for n in (*range(101, 152), 30))
    store = PublicationStore(isolated, ID)
    for _ in range(2):
        _publish(isolated, body, False)
    with store.exclusive():
        first = store.reader()
        assert first.publication["sequence"] == 1 and len(first.history_names()) == 1
        assert [r["song_no"] for r in json.loads(first.current_raw())["songs"]] == [10]
        original = store.repository.full_submission(first.manifest["lastSnapshotKey"])
        assert original["songs"] == body["songs"]
        initial_name, = first.history_names()
        initial = first.history_raw(initial_name)
        assert json.loads(initial)["songs"] == body["songs"]
    _catalog()
    for _ in range(2):
        _publish(isolated, body, False)
    ordinary = read_current_json(isolated, ID)
    assert [(r["song_no"], r["high_score"]) for r in ordinary["songs"]] == [(10, 820000), (30, 920000)]
    for reduced in (False, True):
        store.repository.current_only = reduced
        with store.shared():
            live = store.reader()
            assert live.publication["sequence"] == 2
            assert live.current_raw() == canonical(ordinary)
            prior = live.parent(max_metadata_bytes=1 << 20)
            assert json.loads(prior.current_raw()) == original
            assert prior.publication["sequence"] == 1
            if reduced:
                assert not live.history_names()
            else:
                assert live.history_raw(initial_name) == initial
                delta, = set(live.history_names()) - {initial_name}
                assert live.document("history/" + delta)["songs"] == []


def test_new_legacy_alias_may_introduce_a_conflict_without_growing_the_live_row_count(isolated):
    from taiko_store.reader import score_read_view

    body = sparse(810000)
    body["songs"].append(dict(song_no=20, level=3, high_score=915000))
    _publish(isolated, body, False)
    with score_read_view(isolated, ID) as view:
        row, = view.document()["songs"]
        assert row["high_score"] == 810000 and "_duplicate_chart" not in row
    _catalog(aliases=True)
    for _ in range(2):
        _publish(isolated, body, False)
    with score_read_view(isolated, ID) as view:
        assert view.publication["sequence"] == 2
        row, = view.document()["songs"]
        assert (row["song_no"], row["high_score"], row["_duplicate_chart"]) == (10, 915000, True)
        assert view.parent(max_metadata_bytes=1 << 20).document()["songs"] == body["songs"]


@pytest.mark.parametrize("manual", [False, True])
def test_typed_fields_replay_as_observed_in_history_and_current(isolated, manual):
    from taiko_store.reader import score_read_view

    for seq, value in enumerate((0, False, 0.0, 0, True, 1, 1.0), 1):
        data = example(825000)
        data["songs"][0].update(stage_cnt=value, option_flg=[value])
        data["profile"]["typed"] = [value]
        data["achievement"]["nested"] = {"count": value}
        _publish(isolated, data, manual)
        with score_read_view(isolated, ID) as view:
            assert view.publication["sequence"] == seq
            assert len(view.history_names()) == seq
            history = view.document("history/" + max(view.history_names()))
            assert history["_meta"]["full"] is (seq == 1)
            for field in ("songs", "profile", "achievement"):
                # Python's equality would miss False == 0 == 0.0.
                assert canonical(history[field]) == canonical(view.document()[field]) == canonical(data[field])


@pytest.mark.parametrize("manual", [False, True])
@pytest.mark.parametrize("before,after", [(20, 10), (10, 20), ("0010", 10)])
def test_alias_transition_survives_b30_and_merged_account_reconstruction(isolated, manual, before, after):
    from taiko_bot.portfolio.outcomes import row_chart_id
    from taiko_bot.runtime.player.center.b30_history import _history_snapshot_inputs, _reconstruct_user_snapshots
    from taiko_store.merged_read import _history
    from taiko_store.reader import score_read_view

    _catalog(aliases=True)
    for number, score in ((before, 840000), (after, 890000)):
        body = dict(profile={}, achievement={}, songs=[dict(song_no=number, level=3, high_score=score)])
        _publish(isolated, body, manual)
    with score_read_view(isolated, ID) as view:
        assert view.document()["songs"][0]["high_score"] == 890000
        names = sorted(view.history_names())
        assert len(names) == 2
        for name, number in zip(names, (before, after), strict=True):
            history = json.loads(view.history_raw(name))
            assert history["songs"][0]["song_no"] == number
            assert history["_meta"]["full"] is True and "songs_removed" not in history
        b30 = _reconstruct_user_snapshots(_history_snapshot_inputs(view))
        merged = list(_history(view, list(enumerate(names))))
        for path in (b30, merged):
            # The decoder replaces real aliases only. A zero-padded spelling
            # of the current number retains its original JSON type.
            assert [state["songs"] for _, state in path] == [
                [dict(song_no={20: 10}.get(number, number), level=3, high_score=score)]
                for number, score in ((before, 840000), (after, 890000))]
            assert [row_chart_id(state["songs"][0]) for _, state in path] == ["song:10:course:3"] * 2


def test_joined_columns_preserve_extensions_sides_and_metric_order(isolated):
    from da2.runtime import session
    from da2.slim import repository as slim
    from taiko_store import PublicationStore
    from taiko_store.reader import read_current_json

    _catalog(aliases=True)
    row = dict(song_no=10, level=3, high_score=923450, good_cnt=201, ok_cnt=11, ng_cnt=9,
               combo_cnt=119, pound_cnt=23, best_score_rank=6, stage_cnt=33, clear_cnt=12,
               full_combo_cnt=7, dondaful_combo_cnt=2, option_flg=[1, "01", False],
               nested={"曲": [None, 2**70]})
    p1 = dict(row, side="p1", high_score=617000, good_cnt="107", stage_cnt=2**70)
    p2 = dict(row, side="p2", high_score=813000, ng_cnt=False, combo_cnt=None)
    expected = dict(example(), songs=[p1, p2, row, dict(row, song_no=30)],
                    profile={"gameCostume": {"title": "試験"}}, other=[True, None])
    submitted = dict(expected, songs=[dict(row, song_no=30), dict(row, song_no="00020", level="03"),
                                      dict(p2, side="P2"), p1])
    with PublicationStore(isolated, ID).exclusive() as store:
        live = store.commit({"current": canonical(submitted)})
    assert canonical(read_current_json(isolated, ID)) == canonical(expected)
    with session("score", readonly=True) as cur:
        for history in (False, True):
            state = slim.state(cur, ID, include_history=history)
            assert state.manifest == live and state.raw == canonical(expected)
            assert state.manifest["files"]["current"]["sha256"] == sha256(state.raw).hexdigest()
        assert slim.current_for_profile(cur, ID, title_only=True) == dict(found=True, title="試験")
        subset = slim.current_for_profile(cur, ID, song_no="020", aliases={20: 10})
        assert canonical(subset) == canonical(dict(found=True, songNo=10, songs=[p1, p2, row]))
        assert slim.current_document(cur, ID, songs_only=True, song_id=30) == {"songs": [dict(row, song_no=30)]}


def test_reduced_lease_fences_writes_and_abort_preserves_manifest_history_and_outbox(isolated):
    from da2.runtime import run_id, session
    from psycopg2.errors import LockNotAvailable
    from taiko_store import PublicationError, PublicationStore

    def publish(timeout):
        with PublicationStore(isolated, ID, lock_timeout=timeout).exclusive() as writer:
            return writer.commit({"current": canonical(example(810000))})

    history = "history/data_20261212_100000_000001.json"
    with PublicationStore(isolated, ID).exclusive() as original:
        initial = original.commit({"current": canonical(example(785000)), history: canonical(sparse(785000))})
    live = PublicationStore(isolated, ID)
    live.repository.current_only = True
    with pytest.raises(PublicationError, match="reduced score view"), live.exclusive():
        pytest.fail("reduced repository admitted an exclusive lease")
    with ThreadPoolExecutor(max_workers=1) as workers, live.shared():
        captured = live.reader()
        with pytest.raises(LockNotAvailable):
            workers.submit(publish, 0.1).result(timeout=10)
        assert captured.publication["commitId"] == initial["commitId"]
        assert captured.current_raw() == canonical(example(785000))
    with pytest.raises(PublicationError):
        captured.current_raw()
    with pytest.raises(RuntimeError, match="abort"), original.exclusive():
        original.commit({"current": canonical(example(930000)), history: None})
        assert original.reader().document() == example(930000)
        assert not original.reader().history_names()
        raise RuntimeError("abort")
    with original.shared():
        assert original.view() == initial and original.reader().document(history) == sparse(785000)
    after = publish(5)
    assert after["sequence"] == 2 and after["previousCommitId"] == initial["commitId"]
    with session("score", readonly=True) as cur:
        cur.execute("SELECT count(*) FROM score.outbox WHERE aggregate_id=%s", (f"score/{run_id()}/{ID}",))
        assert cur.fetchone() == (2,)


@pytest.mark.skipif(not os.getenv("DA2_SLIM_TEST_DSN"), reason="private SLIM migration cluster required")
def test_migrated_seal_is_never_an_alias_of_the_publication_that_superseded_it(database):
    from da2.slim import migrate, repository as slim
    import slim_legacy_fixture as legacy

    conn, run = database()
    # An older managed receipt can legitimately be invisible today. Its
    # own revision still proves that it belongs to its own commit.
    older = legacy.revision(legacy.ORDINARY, "parent")
    with conn, conn.cursor() as cur:
        cur.execute("INSERT INTO score.commit_record VALUES (%s,%s,%s,%s,3,NULL,NULL,NULL)",
                    (run, legacy.key(legacy.ORDINARY), legacy.ORDINARY, older))
        legacy.Builder(cur, run).observe(legacy.ORDINARY, older, 0, "current",
                                         legacy.document(legacy.ORDINARY, 843000))
    migrate.migrate(conn, run)
    with conn, conn.cursor() as cur:
        cur.execute("SET LOCAL ROLE da2_score_app")
        old = slim.receipt(cur, legacy.ORDINARY, older, current_only=True)
        assert old["sequence"] == 3
        assert slim.names_object(cur, legacy.ORDINARY, older, old["files"]["current"]["sha256"])
        for sid in (legacy.QUARANTINED, legacy.ACTIVE_SEAL):
            assert slim.state(cur, sid).manifest is None
            assert slim.state(cur, sid, include_history=False).manifest is None
        for sid in (legacy.ORDINARY, legacy.SEALED, *legacy.NATIVE):
            first = slim.state(cur, sid)
            live = slim.state(cur, sid, include_history=False)
            assert live.raw == first.raw and live.document == first.document
            assert [row["song_no"] for row in live.document["songs"]] == [1, 1, 2]
            seq, cid = live.manifest["sequence"], live.manifest["commitId"]
            cur.execute("""SELECT snapshot_key,payload->'origin',payload->'data'
                           FROM da2_slim.score_snapshot WHERE source_id=%s
                           AND payload#>>'{origin,logical_name}'='current'
                           AND payload#>>'{origin,commit_id}'=%s""", (sid, cid))
            rows = cur.fetchall()
            active, = [item for item in rows if item[1]["visible"]]
            for field in ("source_digest", "content_sha256"):
                assert slim.names_object(cur, sid, cid, active[1][field])
            if sid in legacy.NATIVE:
                hidden, = [item for item in rows if not item[1]["visible"]]
                assert hidden[1]["revision"] != cid == active[1]["revision"]
                for field in ("source_digest", "content_sha256"):
                    assert not slim.names_object(cur, sid, cid, hidden[1][field])
                # A differently ordered restore must not pick the older seal.
                cur.execute("""UPDATE da2_slim.score_snapshot SET stored_at=now()+interval '1 day'
                               WHERE source_id=%s AND snapshot_key=%s""", (sid, hidden[0]))
            slim.write_publication(cur, sid, commit_id=uuid4().hex, sequence=seq + 1, parent=cid,
                                   parent_object=live.manifest["files"]["current"]["sha256"],
                                   current=legacy.document(sid, 975000))
            for reduced in (True, False):
                parent = slim.receipt(cur, sid, cid, current_only=reduced)
                assert parent["sequence"] == seq
                assert parent["files"]["current"]["sha256"] == active[1]["content_sha256"]
                if reduced:
                    assert parent["lastSnapshotKey"] == active[0]
                else:
                    assert set(parent["files"]) == set(first.manifest["files"])
                raw = slim.read_object(cur, sid, parent["files"]["current"]["sha256"],
                                       key=parent.get("lastSnapshotKey"))
                assert json.loads(raw) == active[2]


def test_explicit_manual_checkpoint_preserves_unmapped_input_then_tracks_its_removal(isolated):
    from taiko_store import PublicationError, PublicationStore

    body = sparse(820000)
    body["songs"].append(dict(song_no=40, level=3, high_score=922000))
    _publish(isolated, body, True)
    store = PublicationStore(isolated, ID)
    with store.shared():
        live = store.reader().document()
        assert [row["song_no"] for row in live["songs"]] == [10]
        with pytest.raises(PublicationError, match="requires its kernel lock"):
            store.repository.checkpoint_submission(store.view()["lastSnapshotKey"])
    _publish(isolated, live, True)
    with store.exclusive():
        saved = store.view()
        assert saved["sequence"] == 2
        assert store.repository.checkpoint_submission(saved["lastSnapshotKey"]) == body
        assert store.repository.full_submission(saved["lastSnapshotKey"]) is None
    _publish(isolated, sparse(820000), True)
    with store.shared():
        view = store.reader()
        assert view.publication["sequence"] == 3
        full, repeat, removed = [json.loads(view.history_raw(n)) for n in sorted(view.history_names())]
        assert full["songs"] == body["songs"]
        assert repeat["songs"] == [] and "songs_removed" not in repeat
        assert removed["songs"] == [] and removed["songs_removed"] == [[40, 3]]


def test_corrupt_current_cannot_be_republished_and_deletion_is_not_a_score_alias(isolated):
    from da2.slim import repository as slim
    from taiko_store import PublicationError, PublicationStore

    _publish(isolated, sparse(835000), False)
    store = PublicationStore(isolated, ID)
    with store.exclusive():
        first = store.view()
        key, cid = first["lastSnapshotKey"], first["commitId"]
        live_sha = first["files"]["current"]["sha256"]
        cur = store.repository.cursor
        assert slim.names_object(cur, ID, cid, live_sha)
        cur.execute("SAVEPOINT corruption")
        cur.execute("""UPDATE da2_slim.score_snapshot
                       SET payload=jsonb_set(payload,'{data,songs,0,high_score}','995000')
                       WHERE source_id=%s AND snapshot_key=%s""", (ID, key))
        assert cur.rowcount == 1
        for read in (store.repository.checkpoint_submission, store.repository.full_submission):
            with pytest.raises(PublicationError, match="Invalid stored current submission"):
                read(key)
        cur.execute("ROLLBACK TO SAVEPOINT corruption")
        cur.execute("""UPDATE da2_slim.score_snapshot
                       SET payload=jsonb_set(payload,'{origin,logical_name}',to_jsonb('other'::text))
                       WHERE source_id=%s AND snapshot_key=%s""", (ID, key))
        assert not slim.names_object(cur, ID, cid, live_sha)
        cur.execute("ROLLBACK TO SAVEPOINT corruption")
        tombstone = store.commit({"current": None})
        cur.execute("""SELECT payload#>>'{origin,content_sha256}' FROM da2_slim.score_snapshot
                       WHERE source_id=%s AND snapshot_key=%s""", (ID, tombstone["lastSnapshotKey"]))
        empty_sha, = cur.fetchone()
        assert empty_sha and not slim.names_object(cur, ID, tombstone["commitId"], empty_sha)
        assert "current" not in slim.receipt(cur, ID, tombstone["commitId"], current_only=True)["files"]


def test_materialized_delta_cannot_swallow_a_real_pull_or_turn_a_manual_copy_into_proof(isolated):
    from da2.slim import repository as slim
    from taiko_store import PublicationStore

    store = PublicationStore(isolated, ID)
    _publish(isolated, example(801000), False)
    with store.exclusive():
        first = store.view()
        second = slim.write_delta(
            store.repository.cursor, ID, request_key="direct", commit_id=uuid4().hex,
            sequence=2, parent=first["commitId"], expected_base=first["lastSnapshotKey"],
            rows=[dict(song_no=10, level=3, high_score=901000)])
        projected = store.reader().document()
        assert projected["songs"][0]["high_score"] == 901000
    _publish(isolated, projected, True)
    with store.shared():
        assert store.view()["commitId"] == second["commitId"]
        assert len(store.reader().history_names()) == 2
        reduced = slim.state(store.repository.cursor, ID, include_history=False)
        assert reduced.manifest["partialCurrent"] is True
    for _ in range(2):
        _publish(isolated, example(901000), False)
    with store.exclusive():
        view = store.reader()
        assert view.publication["sequence"] == 3
        assert view.parent(max_metadata_bytes=1 << 20).manifest["partialCurrent"] is True
        assert len(view.history_names()) == 3
        newest = json.loads(view.history_raw(max(view.history_names())))
        assert newest["_meta"]["full"] is True
        assert newest["songs"] == example(901000)["songs"]
        assert store.repository.full_submission(view.manifest["lastSnapshotKey"])["songs"] == newest["songs"]
