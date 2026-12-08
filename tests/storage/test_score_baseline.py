"""Synthetic old-current preservation through actual score writer boundaries."""
import hashlib
import io
import json
import os
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from taiko_store import bridge
from taiko_store.publication import PublicationError, PublicationStore
from taiko_store.retention import SCORE_EVIDENCE_GENERATIONS
from taiko_store.score_baseline import ensure_legacy_history_baseline
from taiko_bot.runtime.player.center import daily_ability, userdata_storage

STAMP = datetime(2026, 1, 3, 14, 12, 28, tzinfo=ZoneInfo("Asia/Shanghai")).timestamp()


def scores(value):
    return {"profile": {"userid": "7", "name": "Synthetic"},
            "achievement": {"stage_cnt": value}, "dojo": {"version": "2025"},
            "songs": [{"song_no": 1, "level": 3, "high_score": value}]}


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(userdata_storage, "merge_locked_songs", lambda identity, previous, songs: songs)
    monkeypatch.setattr(daily_ability, "capture_snapshot", lambda *a, **k: None)
    return PublicationStore(tmp_path, "7")


def seed(store, payload=None):
    raw = json.dumps(payload or scores(100), ensure_ascii=False).encode() + b"\n"
    path = store.root / "7data.json"
    path.write_bytes(raw)
    os.utime(path, (STAMP, STAMP))
    return raw


def update(store, value):
    with store.exclusive():
        userdata_storage.save_userdata("7", scores(value), source="wahlap", publication_store=store)


def history(store):
    with store.shared():
        reader = store.reader()
        return {name: json.loads(reader.history_raw(name)) for name in sorted(reader.history_names())}


def test_first_upload_full_then_delta_and_existing_history_unchanged(store):
    update(store, 100)
    first = history(store)
    assert len(first) == 1
    assert next(iter(first.values()))["_meta"]["full"] is True
    update(store, 101)
    following = history(store)
    assert len(following) == 2
    assert following[next(iter(first))] == next(iter(first.values()))
    assert list(following.values())[-1]["_meta"]["full"] is False


@pytest.mark.parametrize("managed", [False, True])
def test_old_current_backfilled_before_update_and_survives_collection(store, managed):
    raw = seed(store)
    if managed:
        with store.exclusive():
            store.adopt()
    update(store, 101)
    archived = history(store)
    assert len(archived) == 2
    baseline = list(archived.values())[0]
    for key in scores(100):
        assert baseline[key] == scores(100)[key]
    assert baseline["_meta"]["full"] is True
    assert baseline["_meta"]["observed_at"].startswith("2026-01-03T14:12:28")
    assert baseline["_meta"]["baseline_time_basis"] == "file-mtime"
    assert baseline["_meta"]["baseline_original_sha256"] == hashlib.sha256(raw).hexdigest()
    assert list(archived.values())[-1]["_meta"]["full"] is False
    for value in range(102, 141):
        update(store, value)
    with store.exclusive():
        store.collect(generations=SCORE_EVIDENCE_GENERATIONS)
    retained = history(store)
    assert len(retained) == 41
    assert retained[next(iter(archived))] == baseline


def test_backfill_is_idempotent_and_keeps_current_bytes_and_times(store):
    raw = seed(store)
    with store.exclusive():
        before = store.reader().file_times("current")
        name = ensure_legacy_history_baseline(store)
        publication = store.reader().publication
        assert store.reader().current_raw() == raw
        assert store.reader().file_times("current") == before
        assert store.reader().file_times("history/" + name) == before
        assert ensure_legacy_history_baseline(store) is None
        assert store.reader().publication == publication


def test_metadata_time_source_and_identity_are_not_taken_from_new_upload(store):
    old = scores(100) | {"_meta": {"source": "hiroba", "source_account": "old-source",
                                  "synced_at": "2026-01-03T06:12:28Z"}}
    seed(store, old)
    update(store, 101)
    baseline = next(iter(history(store).values()))
    assert baseline["_meta"]["observed_at"].startswith("2026-01-03T14:12:28")
    assert baseline["_meta"]["source"] == "hiroba"
    assert baseline["_meta"]["source_account"] == "old-source"
    assert baseline["_meta"]["baseline_time_basis"] == "metadata:synced_at"


def test_delta_only_history_and_unreadable_files_are_preserved(store):
    raw = seed(store)
    folder = store.root / "7"
    folder.mkdir()
    invalid_name = "data_20260101_000000_000000.json"
    delta_name = "data_20260102_000000_000000.json"
    (folder / invalid_name).write_bytes(b"broken")
    (folder / delta_name).write_text(json.dumps({"_meta": {"full": False}, "songs": []}))
    with store.exclusive():
        name = ensure_legacy_history_baseline(store)
        assert name.startswith("data_20260103_")
        assert len(store.reader().history_names()) == 3
        assert store.reader().history_raw(invalid_name) == b"broken"
        assert store.reader().current_raw() == raw


def test_collision_never_overwrites_an_existing_history_file(store):
    raw = seed(store)
    digest = hashlib.sha256(raw).hexdigest()
    folder = store.root / "7"
    folder.mkdir()
    name = f"data_20260103_141228_000000_legacy-baseline_{digest[:16]}.json"
    (folder / name).write_bytes(b"unreadable original history")
    with store.exclusive():
        created = ensure_legacy_history_baseline(store)
        assert created == name.removesuffix(".json") + "_1.json"
        assert store.reader().history_raw(name) == b"unreadable original history"


def test_web_edit_uses_its_own_time_instead_of_inherited_sync_time(store):
    seed(store, scores(100) | {"_meta": {"source": "manual-score", "ts": "2026-01-05 15:30:00",
                                       "synced_at": "2026-01-03T14:12:28"}})
    with store.exclusive():
        name = ensure_legacy_history_baseline(store)
    assert name.startswith("data_20260105_153000_")
    assert history(store)[name]["_meta"]["baseline_time_basis"] == "metadata:ts"


def test_baseline_failure_aborts_update_without_overwriting_old_current(store):
    raw = seed(store)
    def fault(point):
        if point == "intent-durable":
            raise OSError("synthetic baseline persistence failure")
    store.fault = fault
    with pytest.raises(OSError):
        update(store, 101)
    store.fault = lambda point: None
    with store.exclusive():
        assert store.reader().current_raw() == raw


def test_successful_backfill_survives_a_failed_following_update(store):
    raw = seed(store)
    with store.exclusive():
        name = ensure_legacy_history_baseline(store)
    def fault(point):
        if point == "projection-0":
            raise OSError("synthetic update persistence failure")
    store.fault = fault
    with pytest.raises(OSError):
        update(store, 101)
    store.fault = lambda point: None
    with store.exclusive():
        assert store.reader().current_raw() == raw
        assert json.loads(store.reader().history_raw(name))["songs"] == scores(100)["songs"]


def test_pipe_writer_preserves_old_current_and_nonce_retry(store, monkeypatch):
    seed(store)
    nonce = "a" * 32
    messages = [
        {"method": "put", "key": "current", "body": json.dumps(scores(101))},
        {"method": "put", "key": "history/data_20261208_000000_000000.json",
         "body": json.dumps(scores(101) | {"_meta": {"full": True}})},
        {"method": "publish", "transactionId": nonce},
    ]
    messages += messages.copy() + [{"method": "finish"}]
    replies = []
    monkeypatch.setattr(sys, "argv", ["bridge", "--root", str(store.root), "--identity", "7", "--mode", "write"])
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO("".join(json.dumps(m) + "\n" for m in messages).encode())))
    monkeypatch.setattr(bridge, "send", replies.append)
    monkeypatch.setattr(bridge, "capture_current_measurement", lambda *a: None)
    assert bridge.main() == 0
    assert not any("error" in reply for reply in replies)
    assert len(history(store)) == 2
    assert next(iter(history(store).values()))["songs"] == scores(100)["songs"]


def test_sync_receiver_preserves_old_current(store):
    from taiko_bot.services import sync_dispatch_server
    seed(store)
    with store.exclusive():
        sync_dispatch_server.write_local_snapshot("7", scores(101), publication_store=store)
    archived = history(store)
    assert len(archived) == 2
    assert next(iter(archived.values()))["songs"] == scores(100)["songs"]


def test_maintenance_defaults_to_inspection_and_apply_is_repeatable(store, monkeypatch, capsys):
    from taiko_bot.cli import backfill_score_baseline
    raw = seed(store)
    args = ["baseline", "--userdata-dir", str(store.root), "--taiko-id", "7"]
    monkeypatch.setattr(sys, "argv", args)
    backfill_score_baseline.main()
    assert json.loads(capsys.readouterr().out)["applied"] is False
    assert history(store) == {}
    monkeypatch.setattr(sys, "argv", args + ["--apply"])
    backfill_score_baseline.main()
    assert json.loads(capsys.readouterr().out)["accounts"][0]["history"]
    backfill_score_baseline.main()
    assert json.loads(capsys.readouterr().out)["accounts"][0]["history"] is None
    with store.shared():
        assert store.reader().current_raw() == raw
