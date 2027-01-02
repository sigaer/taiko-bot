"""Bounded local pipe protocol for non-Python center adapters.

No listener or credentials. One child owns one kernel lease; EOF, deadline or
process death releases it. Raw inputs travel over stdin, never command text.
"""
from __future__ import annotations

import argparse
import base64
from hashlib import sha256
import json
import os
import signal
import sys
from contextlib import nullcontext, redirect_stdout
from datetime import datetime

from .publication import PublicationStore, PublicationError
from .retention import SCORE_EVIDENCE_GENERATIONS
from .score_baseline import ensure_legacy_history_baseline

MAX_MESSAGE_BYTES = 32 * 1024**2


def send(value):
    encoded = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    if len(encoded.encode()) > MAX_MESSAGE_BYTES:
        raise PublicationError("Publication bridge response limit exceeded")
    sys.stdout.write(encoded + "\n")
    sys.stdout.flush()


def deadline(_signum, _frame):
    raise TimeoutError("Publication bridge lifetime exceeded")


def capture_current_measurement(store):
    """The installed non-Python writer uses the same daily measurement owner.

    Keep scoring out of PublicationStore itself. A derived measurement failure
    must not turn an already committed source mutation into a failed retry.
    """
    try:
        # Cold imports can initialize plugin loggers. Keep those diagnostics
        # on stderr too; stdout is the bridge's strict JSON response channel.
        with redirect_stdout(sys.stderr):
            from taiko_bot.runtime.player.center.daily_ability import capture_snapshot
            current = store.reader().decoded()
            capture_snapshot(store.identity, current.get('songs', []), datetime.now(),
                             userdata_dir=store.root, publication_store=store)
    except Exception as error:
        # No payload, identity, exception text or traceback enters the pipe.
        sys.stderr.write('Daily measurement unavailable (' + type(error).__name__ + ')\n')


def read_object_chunk(store, message, staged, captured=None):
    """Bound pipe responses and resolve only keys in the held source view."""
    key = message.get("key")
    offset = message.get("offset", 0)
    if not isinstance(key, str) or type(offset) is not int or offset < 0:
        raise PublicationError("Invalid object cursor")
    if message.get("staged") is True:
        if staged.get(key) is None:
            raise PublicationError("Missing staged object")
        raw = store.read_object(staged[key])
    else:
        reader = captured or store.reader()
        if reader.current_only is not None and key != "current" and key not in reader.recovered:
            raise PublicationError("Only the current score is available")
        if reader.current_only is None and (reader.manifest is None or key not in reader.manifest["files"]):
            raise PublicationError("Missing published object")
        raw = reader.raw(key)
    if offset > len(raw):
        raise PublicationError("Invalid object cursor")
    return {"chunk": base64.b64encode(raw[offset:offset + 1024**2]).decode("ascii"),
            "bytes": len(raw), "offset": offset, "sha256": sha256(raw).hexdigest()}


def main(*, viewer_owner=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", required=True)
    parser.add_argument("--identity", required=True)
    parser.add_argument("--mode", choices=("read", "write"), required=True)
    parser.add_argument("--lifetime", type=int, default=180)
    args = parser.parse_args()
    if not 1 <= args.lifetime <= 900:
        parser.error("lifetime must be 1..900 seconds")
    signal.signal(signal.SIGALRM, deadline)
    signal.alarm(args.lifetime)
    store = PublicationStore(args.root, args.identity)
    if store.repository is not None:
        store.repository.bridge = args.mode == "write"
        store.repository.stream_reads = args.mode == "read" and "TAIKO_DA2_MODE" in os.environ
        store.repository.viewer_owner = viewer_owner
    lease = store.shared() if args.mode == "read" else store.exclusive()
    staged = {}
    try:
        with lease:
            if args.mode == "write" and store.repository is None:
                store.collect(generations=SCORE_EVIDENCE_GENERATIONS)
            def reading(*, opening=False):
                return store.repository.read_command(opening=opening) if store.repository else nullcontext()

            with reading(opening=True):
                captured = store.reader() if store.repository is not None else None
                ready = {"ready": True, "schema": store.schema, "view": captured.manifest if captured else store.view()}
                if store.repository is not None:
                    ready["storage"] = "postgres"
                    if store.repository.sealed is not None and ready["view"] is None:
                        ready["currentOnly"] = store.repository.sealed
            send(ready)
            while True:
                raw = sys.stdin.buffer.readline(MAX_MESSAGE_BYTES + 1)
                if not raw:
                    if viewer_owner: raise PublicationError("Write abandoned")
                    return 0
                if len(raw) > MAX_MESSAGE_BYTES:
                    raise PublicationError("Publication bridge input limit exceeded")
                message = json.loads(raw)
                method = message.get("method")
                if method == "finish":
                    if viewer_owner:
                        store.repository.cursor.execute("ROLLBACK")
                    send({"finished": True})
                    return 0
                if method == "read-object":
                    with reading():
                        chunk = read_object_chunk(store, message, staged, captured)
                    send(chunk)
                    continue
                if method == "read-native-evidence" and store.repository is not None:
                    # The client cannot select a source, object or revision.
                    if args.mode != "read" or staged:
                        raise PublicationError("Native evidence requires a committed read view")
                    with reading():
                        evidence = store.repository.native_score_evidence(captured.manifest)
                    send(evidence)
                    continue
                if method == "read-daily" and store.repository is not None:
                    from .daily import daily_archive
                    namespace = message.get("namespace", "v1-top20")
                    with reading(), daily_archive(store, namespace, writable=False, window=message.get("window")) as days:
                        response = {"version": 1, "namespace": namespace, "days": days}
                    send(response)
                    continue
                if method == "file-times":
                    if staged:
                        raise PublicationError("Staged metadata is unavailable")
                    with reading():
                        times = (captured or store.reader()).file_times(message.get("key"))
                    send({"times": times})
                    continue
                if args.mode != "write":
                    raise PublicationError("Read lease does not accept mutations")
                if viewer_owner:
                    if method == "lock-charts":
                        from da2.ops.account_worker import lock_charts
                        lock_charts(store.repository, message["charts"])
                        send({"locked": True})
                        continue
                    if (method not in ("put", "publish") or message.get("replaceHistory")
                            or (method == "put" and message.get("key") != "current"
                                and not message.get("key", "").startswith("history/"))):
                        raise PublicationError("Unsupported Viewer mutation")
                if method == "put":
                    key, body = message.get("key"), message.get("body")
                    store._projection_path(key)
                    if not isinstance(body, str):
                        raise PublicationError("Publication body requires text")
                    encoded = body.encode()
                    history_count = sum(name.startswith("history/") for name in staged)
                    if key.startswith("history/") and key not in staged:
                        history_count += 1
                    history_bytes = sum(value["bytes"] for name, value in staged.items()
                                        if name.startswith("history/") and value is not None and name != key)
                    if key.startswith("history/"):
                        history_bytes += len(encoded)
                    if history_count > store.max_history_files or history_bytes > store.max_history_bytes:
                        raise PublicationError("Publication staged batch limit exceeded")
                    staged[key] = store.stage(encoded)
                    send({"staged": True, "reference": staged[key]})
                elif method == "remove":
                    key = message.get("key")
                    store._projection_path(key)
                    staged[key] = None
                    send({"staged": True})
                elif method == "publish":
                    has_current = staged.get('current') is not None
                    if has_current and message.get("replaceHistory") is not True:
                        ensure_legacy_history_baseline(store)
                    before = store.view()
                    view = store.publish(staged, replace_history=message.get("replaceHistory") is True,
                                         transaction_id=message.get("transactionId"))
                    staged.clear()
                    if has_current and (before is None or before['commitId'] != view['commitId']):
                        capture_current_measurement(store)
                    if store.repository is not None:
                        store.repository.acknowledge()
                        if viewer_owner:
                            viewer_owner = None
                            args.mode = "read"
                        captured = None if store.repository.viewer_owner else store.reader()
                    send({"published": True, "view": view})
                elif store.repository is not None and method in {"backup", "purge-archives", "verify-backup", "restore-backup"}:
                    raise PublicationError("File backups are disabled")
                elif method == "backup":
                    if staged:
                        raise PublicationError("Cannot back up a staged mutation")
                    from .backup import export_source_backup
                    backup = export_source_backup(store, message.get("backupKey"))
                    send({"backedUp": True, "backupKey": backup["backupKey"], "source": {"sequence": backup["source"]["sequence"], "commitId": backup["source"]["commitId"]}, "view": store.view()})
                elif method == "purge-archives":
                    from .backup import purge_backup_archives
                    send({"purged": purge_backup_archives(store, message.get("backupKey"))})
                elif method == "verify-backup":
                    if staged:
                        raise PublicationError("Cannot verify a staged mutation")
                    from .backup import verify_source_backup
                    backup = verify_source_backup(store, message.get("backupKey"))
                    send({"verified": True, "backupKey": backup["backupKey"], "source": {"sequence": backup["source"]["sequence"], "commitId": backup["source"]["commitId"]}})
                elif method == "restore-backup":
                    if staged:
                        raise PublicationError("Cannot restore a staged mutation")
                    from .backup import restore_source_backup
                    restore_source_backup(store, message.get("backupKey"), transaction_id=message.get("transactionId"))
                    send({"restored": True, "backupKey": message.get("backupKey"), "view": store.view()})
                elif method == "collect":
                    if staged:
                        raise PublicationError("Cannot collect a staged batch")
                    send({"collected": store.collect(generations=SCORE_EVIDENCE_GENERATIONS)})
                else:
                    raise PublicationError("Unknown publication method")
    except Exception as error:
        # Never include raw payloads, paths, IDs, exception repr or traceback.
        send({"error": "PUBLICATION_FAILURE", "kind": type(error).__name__})
        return 1
    finally:
        signal.alarm(0)


if __name__ == "__main__":
    raise SystemExit(main())
