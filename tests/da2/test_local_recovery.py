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
    old = '00000001000000000000000A.gz'
    keep = [first + '.gz', '00000001000000000000000C.gz', '000000020000000000000001.gz',
            '00000002.history.gz', first + '.00000028.backup.gz', 'extra']
    for name in [old, old[:-3] + '.00000028.backup.gz', *keep]:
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


class _ScriptedCursor:
    """Answers each statement from the longest matching prefix and records what was asked."""

    def __init__(self, answers):
        self.answers = sorted(answers.items(), key=lambda item: -len(item[0]))
        self.seen = []
        self.rows = []
        self.description = None

    def execute(self, sql, params=None):
        text = " ".join(str(sql).split())
        self.seen.append(text)
        for prefix, reply in self.answers:
            if text.startswith(prefix):
                if isinstance(reply, Exception):
                    raise reply
                self.description, self.rows = reply if isinstance(reply, tuple) else (None, reply)
                return
        raise AssertionError("unexpected statement: " + text)

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def fetchall(self):
        return list(self.rows)

    def __iter__(self):
        return iter(self.rows)


def _slim_answers(counts=None, dangling=(0,) * 6, runtime=True):
    from da2.ops.restore_probe import SLIM

    answers = {"SELECT to_regclass('da2_endpoint.business_grant')":
               [("da2_endpoint.business_grant" if runtime else None,)],
               "SELECT (SELECT count(*) FROM da2_slim.chart c": [tuple(dangling)]}
    for name in SLIM:
        answers[f"SELECT count(*) FROM da2_slim.{name}"] = [((counts or {}).get(name, 7),)]
    return answers


def test_restore_reads_the_six_slim_tables_and_their_references(capsys):
    from da2.ops.restore_probe import SLIM, verify_slim

    cur = _ScriptedCursor(_slim_answers())
    verify_slim(cur)
    assert [text for text in cur.seen if text.startswith("SELECT count(*) FROM da2_slim.")] == [
        f"SELECT count(*) FROM da2_slim.{name}" for name in SLIM]
    assert json.loads(capsys.readouterr().out.split("restored slim tables ", 1)[1]) == dict.fromkeys(SLIM, 7)

    for name in SLIM:
        # A restored table without rows is not a usable copy of a running system.
        with pytest.raises(RuntimeError):
            verify_slim(_ScriptedCursor(_slim_answers(counts={name: 0})))
    for position in range(6):
        dangling = [0] * 6
        dangling[position] = 1
        with pytest.raises(RuntimeError):
            verify_slim(_ScriptedCursor(_slim_answers(dangling=dangling)))

    # A cluster that never held the runtime has no slim tables to read.
    empty = _ScriptedCursor(_slim_answers(runtime=False))
    verify_slim(empty)
    assert len(empty.seen) == 1


def test_restore_skips_only_the_import_whose_documents_were_retired(monkeypatch, capsys):
    import types

    import psycopg2

    from da2.engine import fingerprint
    from da2.ops import restore_probe

    source = {name: {"fields": ["id", "value"], "domain": domain} for name, domain in (
        ("web_song_locks", "score"), ("taiko_source_lifecycle", "score"), ("web_user_accounts", "identity"))}
    for name, values in (
        ("da2_identity", {}),
        ("da2_identity.delta", {"EXTENSIONS": [], "SOURCE": source}),
        ("da2_identity.core_delta", {"GROUPS": {"score": ["web_song_locks", "taiko_source_lifecycle"],
                                                "identity": ["web_user_accounts"]}}),
        ("da2_identity.native_delta", {"TABLES": {}, "fields": None, "readback": None}),
    ):
        module = types.ModuleType(name)
        module.__dict__.update(values)
        monkeypatch.setitem(sys.modules, name, module)

    columns = [types.SimpleNamespace(name=name) for name in ("run_id", "partition_key", "id", "value")]
    node = ("doc", "", "text", "kept", None, None)
    plain = fingerprint({"web_song_locks": [(1, "a")], "document_node": []})
    documented = fingerprint({"web_user_accounts": [(2, "doc")], "document_node": [node]})

    def answers(**changes):
        return {
            "SELECT run_id,partition_key,expected_count,expected_hash FROM score.partition": [
                ("run", "core/web_song_locks/00000000", *plain),
                # Whatever was recorded for this import can no longer be reproduced.
                ("run", "core/taiko_source_lifecycle/00000000", 999, "0" * 64)],
            "SELECT run_id,partition_key,expected_count,expected_hash FROM identity.partition": [
                ("run", "core/web_user_accounts/00000000", *documented)],
            "SELECT * FROM score.web_song_locks": (columns, [("run", "core/web_song_locks/00000000", 1, "a")]),
            "SELECT * FROM identity.web_user_accounts": (
                columns, [("run", "core/web_user_accounts/00000000", 2, "doc")]),
            "SELECT * FROM identity.document_node": [("run", "core/web_user_accounts/00000000", *node)],
            "SELECT run_id,expected_count,expected_hash FROM principal.partition": [],
            **changes,
        }

    cur = _ScriptedCursor(answers())
    restore_probe.verify_viewer(cur)
    asked = " | ".join(cur.seen)
    assert "score.document_node" not in asked and "score.taiko_source_lifecycle" not in asked
    assert "identity.document_node" in asked
    out = capsys.readouterr().out
    assert "restored document nodes 1 imports with retired documents 1" in out
    assert "restored verified Viewer batches 2 rows 2" in out

    # The imports that are still compared must still match.
    with pytest.raises(RuntimeError, match="score.web_song_locks"):
        restore_probe.verify_viewer(_ScriptedCursor(answers(**{
            "SELECT * FROM score.web_song_locks": (columns, [("run", "core/web_song_locks/00000000", 1, "b")])})))
    # Documents missing anywhere else are a failed restore, not a retirement.
    with pytest.raises(psycopg2.errors.UndefinedTable):
        restore_probe.verify_viewer(_ScriptedCursor(answers(**{
            "SELECT * FROM identity.document_node": psycopg2.errors.UndefinedTable("identity.document_node")})))
    with pytest.raises(RuntimeError, match="identity.web_user_accounts"):
        restore_probe.verify_viewer(_ScriptedCursor(answers(**{"SELECT * FROM identity.document_node": []})))


def test_viewer_extension_checks_original_columns_after_ticket_number_added(monkeypatch):
    import types
    from da2.engine import fingerprint
    from da2.ops.restore_probe import verify_viewer

    name = 'web_support_tickets'
    source = {name: dict(domain='community', fields=['id', 'subject'])}
    for module, attrs in (
        ('da2_identity', {}),
        ('da2_identity.delta', dict(EXTENSIONS=[name], SOURCE=source)),
        ('da2_identity.core_delta', dict(GROUPS={})),
        ('da2_identity.native_delta', dict(TABLES={}, fields=None, readback=None)),
    ):
        monkeypatch.setitem(sys.modules, module, types.SimpleNamespace(**attrs))
    columns = [types.SimpleNamespace(name=k) for k in ('run_id', 'partition_key', 'id', 'subject', 'ticket_no')]
    expected = fingerprint({name: [(42, 'original')]})

    def cursor(subject):
        return _ScriptedCursor({
            'SELECT run_id,partition_key,expected_count,expected_hash FROM community.partition':
                [('run', 'page', *expected)],
            'SELECT * FROM community.web_support_tickets':
                (columns, [('run', 'page', 42, subject, 'new')]),
            'SELECT run_id,expected_count,expected_hash FROM principal.partition': [],
        })

    verify_viewer(cursor('original'))
    with pytest.raises(RuntimeError, match='community.web_support_tickets'):
        verify_viewer(cursor('changed'))
