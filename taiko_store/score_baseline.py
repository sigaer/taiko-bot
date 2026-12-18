"""Preserve an unarchived current score before a score writer replaces it.

Score interpretation belongs at this writer boundary, outside PublicationStore.
The history-only commit leaves current bytes and their original times untouched.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from zoneinfo import ZoneInfo

from .publication import PublicationError

_LOCAL_TIME = ZoneInfo("Asia/Shanghai")


def _full_shape(payload):
    return (isinstance(payload, dict)
            and isinstance(payload.get("profile"), dict)
            and isinstance(payload.get("achievement"), dict)
            and isinstance(payload.get("songs"), list))


def has_full_history(reader):
    for name in reader.history_names():
        try:
            snapshot = reader.document("history/" + name)
        except (ValueError, FileNotFoundError):
            continue
        if not _full_shape(snapshot):
            continue
        meta = snapshot.get("_meta")
        if not meta or isinstance(meta, dict) and meta.get("full") is True:
            return True
    return False


def _parse_time(value):
    if not isinstance(value, str):
        return None
    try:
        stamp = datetime.fromisoformat(value)
    except ValueError:
        for pattern in ("%Y%m%d_%H%M%S_%f", "%Y%m%d_%H%M%S"):
            try:
                stamp = datetime.strptime(value, pattern)
                break
            except ValueError:
                pass
        else:
            return None
    if stamp.tzinfo is not None:
        stamp = stamp.astimezone(_LOCAL_TIME).replace(tzinfo=None)
    return stamp


def _observation_time(meta, mtime):
    # Web mutations can inherit the last upstream sync metadata. Their own ts
    # is the observation time, matching the annual history reconstruction rule.
    source = str(meta.get("source") or "").replace("_", "-")
    manual = source in {"web-account", "manual-score", "web-score-import", "manual-score-delete"}
    keys = ("ts",) if manual else ("observed_at", "observedAt", "synced_at", "ts")
    for key in keys:
        stamp = _parse_time(meta.get(key))
        if stamp is not None:
            return stamp, "metadata:" + key
    return datetime.fromtimestamp(mtime, _LOCAL_TIME).replace(tzinfo=None), "file-mtime"


def ensure_legacy_history_baseline(store):
    """Return the preserved history key, or None when no backfill is needed.

    Caller must hold Source EX. Failure aborts the subsequent score update;
    successful backfill is independently durable even if that update fails.
    Existing history is never replaced. Missing current is a normal first upload.
    """
    store._require_lock(write=True)
    reader = store.reader()
    if has_full_history(reader):
        return None
    try:
        original = reader.current_raw()
    except FileNotFoundError:
        return None
    try:
        payload = reader.document() if store.repository is not None else json.loads(original)
    except ValueError as error:
        raise PublicationError("Cannot preserve invalid current scores") from error
    if not _full_shape(payload):
        # The generic pipe also accepts opaque non-score documents. Never
        # label a partial document as a complete score baseline.
        return None
    original_meta = payload.get("_meta") or {}
    if not isinstance(original_meta, dict):
        raise PublicationError("Cannot preserve invalid current score metadata")
    times = reader.file_times("current")
    stamp, time_basis = _observation_time(original_meta, times["mtime"])
    digest = hashlib.sha256(original).hexdigest()
    payload["_meta"] = {
        **original_meta,
        "full": True,
        "observed_at": stamp.isoformat(timespec="microseconds"),
        "baseline_time_basis": time_basis,
        "baseline_original_sha256": digest,
        "baseline_original_mtime": times["mtime"],
        "baseline_original_ctime": times["ctime"],
    }
    # Allocate without overwriting even an unreadable pre-existing history file.
    prefix = f"data_{stamp:%Y%m%d_%H%M%S_%f}_legacy-baseline_{digest[:16]}"
    names = set(reader.history_names())
    name = prefix + ".json"
    suffix = 0
    while name in names:
        suffix += 1
        name = f"{prefix}_{suffix}.json"
    key = "history/" + name
    raw = json.dumps(payload, ensure_ascii=False, indent=4, allow_nan=False).encode("utf-8")
    reference = store.stage(raw)
    store.publish({key: reference}, filesystem_times={
        "fileMtimes": {key: times["mtime"]}, "fileCtimes": {key: times["ctime"]},
    })
    return name
