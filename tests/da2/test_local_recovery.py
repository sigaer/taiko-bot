from io import BytesIO
import json
import subprocess
import sys

import pytest


def test_current_reader_starts_without_offline_imports():
    subprocess.run([sys.executable, "-B", "-c", """
import sys
from da2.ops.read_worker import current
from da2.score_repo import ScoreRepository
from taiko_bot.catalog_identity import canonical_song_id

assert canonical_song_id(9, {9: 11}) == 11
assert {"taiko_bot.settings", "taiko_store", "da2.snapshot"}.isdisjoint(sys.modules)
from taiko_bot import get_settings
from taiko_bot import settings
assert get_settings is settings.get_settings
"""], check=True)


def test_read_scope():
    from da2.ops.read_worker import request
    spec = dict(run='r', pin='123', identity='12345', lifetime=30)
    def frame(**changes):
        return BytesIO(json.dumps(dict(spec, **changes)).encode()+b'\n')
    assert request(frame(), 'r', '123') == spec
    for invalid in [dict(lifetime=True), dict(lifetime=901), dict(identity='../'),
                    dict(pin='321'), dict(run='x'), dict(mode='write')]:
        with pytest.raises(ValueError):
            request(frame(**invalid), 'r', '123')


def test_wal_retention(tmp_path, monkeypatch):
    from da2.ops import local_backup as b
    root, spool = tmp_path / 'backup', tmp_path / 'wal'
    root.mkdir()
    spool.mkdir()
    monkeypatch.setattr(b, 'ROOT', root)
    monkeypatch.setattr(b, 'SPOOL', spool)
    first = '00000001000000000000000B'
    info = dict(cluster='id', first=first)
    old = '00000001000000000000000A'
    keep = [first, '00000001000000000000000C', '000000020000000000000001', '00000002.history', 'extra']
    for name in [old, *keep]:
        (spool / name).write_bytes(b'x')
    monkeypatch.setattr(b, 'stored', lambda _: None)
    with pytest.raises(RuntimeError):
        b.prune(None, info)
    assert (spool/old).is_file()
    monkeypatch.setattr(b, 'stored', lambda _: info)
    b.prune(None, info)
    assert set(p.name for p in spool.iterdir()) == set(keep)


def test_projection_channel_only_accepts_read_shapes():
    from da2.ops.read_worker import request

    def read(args, **changes):
        data = {"run": "r", "pin": "123", "kind": "current", "args": args, **changes}
        return request(BytesIO(json.dumps(data).encode() + b"\n"), "r", "123")

    for args in [["10001", "title"], ["10001", "songs"], ["10001", "songs", "43"]]:
        assert read(args)["args"] == args
    for args in [[], ["a", "write"], ["a", "title", "1"], ["a", "songs", True],
                 ["../a", "songs"], ["a", "songs", "1", "3"], ["a", "songs", "0"]]:
        with pytest.raises(ValueError):
            read(args)
    for extra in [dict(run="missing"), dict(pin="0"), dict(mode="write"), dict(kind="other")]:
        with pytest.raises(ValueError):
            read(["10001", "songs"], **extra)


def test_restore_compares_imported_fields_without_runtime_sync_columns():
    from types import SimpleNamespace
    from da2.ops.restore_probe import imported_rows

    class Rows(list):
        description = [SimpleNamespace(name=s) for s in (
            "run_id", "partition_key", "id", "target_ids_json_document", "result_json_document",
            "target_ids", "results", "signed_results",
        )]

    cur = Rows([("run", "old", 42, "targets", "results", None, None, None)])
    fields = ["result_json", "id", "target_ids_json"]
    assert imported_rows(cur, fields) == [(42, "targets", "results")]
    with pytest.raises(RuntimeError):
        imported_rows(cur, fields + ["missing"])

    cur.description = [SimpleNamespace(name=s) for s in (
        "run_id", "partition_key", "id", "original_bytes", "outcome",
    )]
    cur[:] = [("run", "older", 45, 18, None)]
    assert imported_rows(cur, ["id", "original_bytes"]) == [(45, 18)]


def test_watch_distinguishes_query_round_trips_from_stuck_transactions(monkeypatch):
    from da2.ops import watch
    from unittest.mock import MagicMock

    cur = MagicMock()
    pauses = []
    monkeypatch.setattr(watch.time, "sleep", pauses.append)
    between = (11, 100, "idle in transaction")
    aborted = (14, 200, "idle in transaction (aborted)")
    cur.__iter__.side_effect = [
        iter([between, (12, 101, "active")]), iter([(11, 102, between[2])]),
        iter([between]), iter([between]),
        iter([aborted]), iter([]),
    ]
    assert watch.session_metrics(cur, {}) == dict(app_sessions=2, idle_tx=1, idle_tx_confirmed=0)
    assert watch.session_metrics(cur, {})["idle_tx_confirmed"] == 1
    assert watch.session_metrics(cur, {})["idle_tx_confirmed"] == 1
    assert watch.session_metrics(cur, {})["idle_tx_confirmed"] == 0
    assert pauses == [.1, .1]
    assert sum(call.args == ("SELECT pg_stat_clear_snapshot()",) for call in cur.execute.call_args_list) == 2
