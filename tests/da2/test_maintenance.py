"""Synthetic only. No real supervisor, database or filesystem outside temp and source."""
from datetime import datetime, timezone, timedelta
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2] / "maintenance/da2"
sys.path.insert(0, str(ROOT))
import policy as p
import evidence as e
import host
import fences
import window as w
sys.path.pop(0)


def raw(value):
    return json.dumps(value).encode()


H = p.digest(b"sample")
WIN = "DA2-20261214-abcdef01"


def marks():
    now = datetime.now(timezone.utc).isoformat()
    return dict(window=WIN, domains={
        name: dict(started=now, ended=now, source_version="v1", cursor="1", mapping_version="m1",
                   files_sha256=H, db_sha256=H, events_sha256=H, isolation_sha256=H,
                   inflight=0, unknown=0, rows=3, quarantined=1)
        for name in p.DOMAINS})


def delta(snapshot):
    return dict(window=WIN, snapshot_sha256=p.digest(snapshot), domains={
        name: dict(inserted=1, already_verified=1, quarantined=1, differences=0, unknown=0,
                   duplicate_effects=0, dangling=0, unverified_partitions=0, expected_sha256=H,
                   readback_sha256=H, partitions_sha256=H) for name in p.DOMAINS})


def parity():
    return dict(window=WIN, unknown=0, unmatched=0, pg_effects=2, reverse_verified=2,
                domains={name: dict(expected=H, legacy=H) for name in p.DOMAINS})


class WindowTest(unittest.TestCase):
    def test_scope_and_dry_run(self):
        for args in (["plan"], ["--scope", "other", "plan"], ["--scope", p.SCOPE, "nginx.service"],
                     ["--scope", p.SCOPE, "--apply", "--dry-run", "schedule"]):
            self.assertNotEqual(subprocess.run([sys.executable, "-IB", ROOT, *args], capture_output=True).returncode, 0)
        out = subprocess.check_output([sys.executable, "-IB", ROOT, "--scope", p.SCOPE, "--dry-run", "plan"])
        self.assertEqual([json.loads(line)["step"] for line in out.splitlines()], list(p.GATES))
        self.assertFalse(set(p.ORDER).intersection(p.SHARED + p.WATCH))
        self.assertEqual(w.expected_active("freeze"), set())
        self.assertEqual(w.expected_active("traffic"), set(p.ORDER))
        self.assertEqual(w.expected_active("reopen"), set(p.ORDER))

    def test_evidence_tamper_replay_and_expiry(self):
        expected = w.identity(WIN, "mains", H, w.ZERO)
        proof = {k: b"valid" for k in p.GATES["mains"].split()}
        r = dict(expected, decision="OWNER_APPROVED", owner_record=H, issued=time.time() - 1,
                 expires=time.time() + 300, checks={k: p.digest(v) for k, v in proof.items()})
        w.validate(r, expected, proof)
        for k, value in (("expires", 0), ("host", "other"), ("step", "schedule"), ("previous", H),
                         ("units", w.ZERO), ("decision", "pending"), ("checks", {})):
            with self.subTest(k=k), self.assertRaises(ValueError):
                w.validate(dict(r, **{k: value}), expected, proof)
        with self.assertRaises(ValueError):
            w.validate(r, expected, dict(proof, **{"worker-exit": b"invalid"}))

    def test_incomplete_sources_rejected(self):
        frozen = datetime.now(timezone.utc) - timedelta(minutes=1)
        for k, value in (("unknown", 1), ("inflight", 2), ("rows", True), ("source_version", ""),
                         ("started", "2020-01-01T00:00:00+00:00"), ("db_sha256", "missing")):
            doc = marks()
            doc["domains"]["Identity"][k] = value
            with self.subTest(k=k), self.assertRaises(ValueError):
                e.check_marks(raw(doc), WIN, frozen)
        del doc["domains"]["Admin"]
        with self.assertRaises(ValueError):
            e.check_marks(raw(doc), WIN, frozen)
        with self.assertRaises(ValueError):
            e.decode(b'{"unknown":1,"unknown":0}')

    def test_delta_fails_closed(self):
        m = marks()
        snapshot = raw(m)
        for k, v in (("inserted", 2), ("duplicate_effects", 1), ("readback_sha256", w.ZERO),
                     ("dangling", 1), ("unverified_partitions", 1), ("quarantined", 0)):
            d = delta(snapshot)
            d["domains"]["Makina"][k] = v
            with self.subTest(k=k), self.assertRaises(ValueError):
                e.check_delta(raw(d), m["domains"], snapshot, WIN)
        with self.assertRaises(ValueError):
            e.check_delta(raw(delta(snapshot)), m["domains"], snapshot + b" ", WIN)

    def test_no_blind_rollback(self):
        self.assertFalse(p.allowed("freeze", "legacy"))
        self.assertFalse(p.allowed("isolate", "resume"))
        self.assertFalse(p.allowed("growth", "traffic"))
        with self.assertRaises(ValueError):
            e.check_rollback(dict(parity(), reverse_verified=1), WIN)
        mismatch = parity()
        mismatch["domains"]["Worker"]["legacy"] = w.ZERO
        with self.assertRaises(ValueError):
            e.check_rollback(mismatch, WIN)

    def test_process_and_db_required(self):
        units = {u: {"ActiveState": "inactive"} for u in p.ORDER}
        with patch.multiple(host, status=lambda: units, safe=lambda u: None, listeners=lambda: {},
                            command=lambda *args: "", CRON=Path("/nonexistent/cron"),
                            candidates=lambda: {"9999999": ["write-fd"]}), patch.object(host, "mysql_zero") as db:
            with self.assertRaises(ValueError):
                host.frozen({}, {})
            db.assert_not_called()

    def test_no_stop_on_drift(self):
        with patch.multiple(host, status=lambda: {}, safe=lambda u: None, scope_id=lambda u: H), \
                patch.object(host, "command") as cmd:
            with self.assertRaises(ValueError):
                host.transition("mains", w.ZERO)
            cmd.assert_not_called()

    def test_forward_and_rollback_with_fake_supervisor(self):
        active = set(p.ORDER)
        calls = []

        def status():
            return {k: {"ActiveState": "active" if k in active else "inactive"} for k in p.ORDER}

        def command(*args):
            self.assertEqual(args[:2], (host.CTL, "--job-mode=fail"))
            self.assertIn(args[3], p.ORDER)
            calls.append(args[2:])
            (active.add if args[2] == "start" else active.remove)(args[3])

        with tempfile.TemporaryDirectory() as tmp, patch.multiple(
                host, CRON=Path(tmp) / "cron", safe=lambda u: None, status=status,
                scope_id=lambda u: H, command=command, frozen=lambda *a: None, listeners=lambda: {},
                PORTS={}), patch.object(w, "private", lambda *args: None), patch.multiple(
                    fences, OPEN=Path(tmp) / "edge", HELD=Path(tmp) / "held"), patch.object(
                        fences, "check_cron", lambda path: p.digest(path.read_bytes())):
            root = Path(tmp)
            host.CRON.write_bytes(b"cron")
            accounts = dict(users=["a", "b"], observer="c", server_uuid="sample")
            (root / "observer.json").write_bytes(raw(accounts))
            previous = w.ZERO
            for step in p.GATES:
                files = {}
                for key in p.GATES[step].split():
                    data = {"accounts": raw(accounts), "cwd-review": b"{}", "legacy-parity": raw(parity()),
                            "watermarks": raw(marks())}.get(key, b"operator review")
                    if key == "reconciliation":
                        data = raw(delta((root / "snapshot.watermarks").read_bytes()))
                    (root / (step + "." + key)).write_bytes(data)
                    files[key] = p.digest(data)
                approval = dict(w.identity(WIN, step, H, previous), owner_record=H, decision="OWNER_APPROVED",
                                issued=time.time(), expires=time.time() + 60, checks=files)
                (root / (step + ".approval")).write_bytes(raw(approval))
                previous = w.execute(root, WIN, step)["previous"]
                if step != "hold":
                    self.assertEqual(active, w.expected_active(step))
            self.assertEqual([u for op, u in calls if op == "stop"], list(p.ORDER) * 2)
            self.assertEqual(len(calls), len(p.ORDER) * 4)


if __name__ == "__main__":
    unittest.main()
