from __future__ import annotations

import hashlib
import os
from datetime import datetime, timedelta
from typing import Any, Dict, Optional, Set, Tuple

import ujson as json

from taiko_bot.runtime.paths import root as _runtime_root
from taiko_store import PublicationStore, PublicationError
from taiko_store.retention import SCORE_EVIDENCE_GENERATIONS
from taiko_store.score_baseline import ensure_legacy_history_baseline, has_full_history

from taiko_bot.runtime.player.center.taiko_db import get_taiko_db_connection

TAIKO_SONG_DIR = str(_runtime_root() / 'userdata/')

def _load_locked_song_keys(user_id: str) -> Set[Tuple[int, int]]:
    if "TAIKO_DA2_RUN_ID" in os.environ:
        from da2.runtime_score import locked_song_keys
        return locked_song_keys(user_id)
    try:
        connection = get_taiko_db_connection()
    except Exception as error:
        raise PublicationError("Score write-lock database is unavailable") from error

    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT song_no, level
                FROM web_song_locks
                WHERE taiko_id=%s AND is_locked=1
                """,
                (str(user_id),),
            )
            return {
                (int(song_no), int(level))
                for song_no, level in cursor.fetchall()
            }
    except Exception as error:
        raise PublicationError("Score write-lock query failed") from error
    finally:
        connection.close()

def merge_locked_songs(user_id: str, previous_payload: Any, latest_songs: list) -> list:
    if not isinstance(previous_payload, dict):
        return latest_songs

    locked_keys = _load_locked_song_keys(user_id)
    if not locked_keys:
        return latest_songs

    # Locks use the canonical catalog ID, while incoming and immutable stored
    # publications may still carry a historical ID. Compare their identity
    # without rewriting the score records themselves.
    from taiko_bot.catalog_identity import load_identity_map, canonical_song_id
    aliases = load_identity_map(_runtime_root() / "songs/song_data.json")
    def chart_key(song):
        return (canonical_song_id(song.get("song_no", 0), aliases), int(song.get("level", 0)))
    locked_keys = {(canonical_song_id(sid, aliases), level) for sid, level in locked_keys}

    prev_songs = previous_payload.get("songs", [])
    prev_map = {
        chart_key(song): song
        for song in prev_songs
    }
    merged = []
    seen = set()
    for song in latest_songs:
        key = chart_key(song)
        if key in locked_keys and key in prev_map:
            merged.append(prev_map[key])
        else:
            merged.append(song)
        seen.add(key)

    for key in locked_keys:
        if key not in seen and key in prev_map:
            merged.append(prev_map[key])

    return merged

def save_userdata(
    user_id: str,
    userdata: Dict[str, Any],
    *,
    source: Optional[str] = None,
    publication_store: Optional[PublicationStore] = None,
    on_commit=None,
) -> None:
    user_id = str(user_id).strip()
    if not user_id:
        raise ValueError("user_id is required")

    if publication_store is not None:
        # A synchronous authenticated acquisition may already own Source EX.
        # Reuse that exact lease; never open another EX or upgrade a SH lease.
        publication_store._require_lock(write=True)
        if publication_store.identity != user_id:
            raise PublicationError("Acquisition source does not match its lease")
        publication_store.collect(generations=SCORE_EVIDENCE_GENERATIONS)
        _save_userdata_locked(publication_store, user_id, userdata, source=source, on_commit=on_commit)
        return

    store = PublicationStore(os.getenv("TAIKO_USERDATA_DIR") or TAIKO_SONG_DIR, user_id)
    with store.exclusive():
        # Collect before the mutation; maintenance failure cannot misreport an
        # already committed score sync as an unsuccessful acquisition.
        store.collect(generations=SCORE_EVIDENCE_GENERATIONS)
        _save_userdata_locked(store, user_id, userdata, source=source, on_commit=on_commit)

def _history_filename(observed_at, existing_names):
    existing_names = set(existing_names)
    candidate = observed_at
    while True:
        name = f"data_{candidate:%Y%m%d_%H%M%S_%f}.json"
        if name not in existing_names:
            return name
        # Resolve an actual collision locally without changing observation time.
        candidate += timedelta(microseconds=1)


def _business_content(value):
    """Ignore receipt timestamps, keeping counters, provenance, options and play times."""
    meta = {k: v for k, v in (value.get("_meta") or {}).items()
            if k not in ("ts", "synced_at", "content_sha256")}
    songs = sorted(value["songs"], key=lambda song: (
        str(song.get("song_no")), str(song.get("level")), str(song.get("side", "single"))))
    # Python considers False, 0 and 0.0 equal. Their score evidence differs.
    return json.dumps({**value, "_meta": meta, "songs": songs}, ensure_ascii=False, sort_keys=True)


def _save_userdata_locked(store, user_id, userdata, *, source=None, on_commit=None):
    ensure_legacy_history_baseline(store)
    reader = store.reader()

    now = datetime.now()
    incoming_meta = userdata.get("_meta") if isinstance(userdata.get("_meta"), dict) else {}
    normalized_source = str(
        source
        or incoming_meta.get("source")
        or ((userdata.get("profile") or {}).get("_source") if isinstance(userdata.get("profile"), dict) else "")
        or "unknown"
    ).strip().lower().replace("_", "-")
    source_account = str(
        incoming_meta.get("source_account")
        or incoming_meta.get("sourceAccount")
        or user_id
    ).strip()
    merge_topology = (
        incoming_meta.get("merge_topology")
        or incoming_meta.get("mergeTopology")
        or incoming_meta.get("member_ids")
        or []
    )
    if not isinstance(merge_topology, list):
        merge_topology = []

    ts = now.strftime("%Y%m%d_%H%M%S_%f")
    history_name = _history_filename(now, reader.history_names())

    prev_data = None
    try:
        prev_data = reader.document() if store.repository is not None else json.loads(reader.current_raw())
    except FileNotFoundError:
        pass
    except ValueError:
        if reader.manifest is not None:
            raise PublicationError("Committed current score JSON is invalid")
        # Preserve the legacy full-baseline rule; adoption retains these bytes.

    panel_data = userdata.get("profile", {})
    count_data = userdata.get("achievement", {})
    dojo_data = userdata.get("dojo", {})
    song_list = userdata.get("songs", [])

    song_list = merge_locked_songs(user_id, prev_data, song_list)
    userdata = {
        **userdata,
        "_meta": {
            **incoming_meta,
            "full": True,
            "ts": ts,
            "source": normalized_source,
            "source_account": source_account,
            "merge_topology": merge_topology,
            "schema_version": 2,
            "synced_at": now.isoformat(timespec="seconds"),
        },
        "profile": panel_data,
        "songs": song_list,
        "achievement": count_data,
        "dojo": dojo_data,
    }
    # SLIM reconstructs the live rows with numeric IDs, explicit NULL fields
    # and one winner per chart. For a new pull compare the submitted document
    # as well, including duplicate and as-yet-unmapped rows.
    repeated = False
    if store.repository is not None and prev_data is not None and reader.manifest is not None:
        submitted = store.repository.full_submission(reader.manifest.get("lastSnapshotKey"))
        before = _business_content(userdata)
        repeated = before == _business_content(submitted or prev_data)
        # A locked chart is returned verbatim from the live projection.
        if (not repeated and submitted is not None
                and len(submitted["songs"]) == len(prev_data["songs"])):
            repeated = before == _business_content(prev_data)
        if submitted is not None:
            prev_data = submitted
    if repeated:
        committed = reader.manifest
    else:
        def _content_hash(value: Dict[str, Any]) -> str:
            normalized = dict(value)
            meta = dict(normalized.get("_meta") or {})
            meta.pop("content_sha256", None)
            normalized["_meta"] = meta
            canonical = json.dumps(normalized, ensure_ascii=False, sort_keys=True)
            return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

        userdata["_meta"]["content_sha256"] = _content_hash(userdata)
        payload = json.dumps(userdata, ensure_ascii=False, indent=4)

        def _build_song_map(songs):
            # History uses (song, level) keys. Preserve all observed rows for
            # a changed key, including conflicting and side-specific rows.
            song_map = {}
            for song in songs or []:
                key = (song.get("song_no"), song.get("level"))
                song_map.setdefault(key, []).append(song)
            return song_map

        snapshot_meta = {
            "full": False,
            "ts": ts,
            "source": normalized_source,
            "source_account": source_account,
            "merge_topology": merge_topology,
            "schema_version": 2,
            "synced_at": now.isoformat(timespec="seconds"),
        }
        delta_snapshot: Dict[str, Any] = {"_meta": snapshot_meta}
        if prev_data and isinstance(prev_data, dict):
            if not has_full_history(reader):
                delta_snapshot = {
                    "_meta": {**snapshot_meta, "full": True},
                    "profile": panel_data,
                    "achievement": count_data,
                    "songs": song_list,
                    "dojo": dojo_data,
                }
            else:
                prev_songs = prev_data.get("songs", [])
                prev_map = _build_song_map(prev_songs)
                new_map = _build_song_map(song_list)
                changed_songs = []
                for key, group in new_map.items():
                    if prev_map.get(key) != group:
                        changed_songs.extend(group)
                removed = [key for key in prev_map.keys() if key not in new_map]

                if prev_data.get("profile") != panel_data:
                    delta_snapshot["profile"] = panel_data
                if prev_data.get("achievement") != count_data:
                    delta_snapshot["achievement"] = count_data
                if prev_data.get("dojo") != dojo_data:
                    delta_snapshot["dojo"] = dojo_data
                delta_snapshot["songs"] = changed_songs
                if removed:
                    delta_snapshot["songs_removed"] = removed
        else:
            delta_snapshot = {
                "_meta": {**snapshot_meta, "full": True},
                "profile": panel_data,
                "achievement": count_data,
                "songs": song_list,
                "dojo": dojo_data,
            }

        delta_snapshot["_meta"]["content_sha256"] = _content_hash(delta_snapshot)
        committed = store.commit({
            "current": payload.encode("utf-8"),
            "history/" + history_name: json.dumps(delta_snapshot, ensure_ascii=False, indent=4).encode("utf-8"),
        })

    def notify(manifest):
        try:
            on_commit(manifest, song_list)
        except Exception:
            # An optional consumer must not change the result of a successful
            # authoritative score write. Its missing receipt is an unknown.
            import logging
            logging.getLogger(__name__).exception("Optional score observation receipt unavailable")

    if on_commit is not None:
        notify(committed)

    # Persist the daily value at snapshot creation, before future model changes.
    # A chart failure must not turn a successfully saved score sync into a retry.
    try:
        from .daily_ability import capture_snapshot
        capture_snapshot(user_id, song_list, now, userdata_dir=store.root, publication_store=store, repeated=repeated)
    except Exception:
        import logging
        logging.getLogger(__name__).exception("Daily ability capture failed")

    if on_commit is not None:
        # A daily-ability update may advance the commit without changing the
        # current score object. Bind that receipt explicitly under the same EX.
        try:
            latest = store.view()
            if (latest and latest['commitId'] != committed['commitId']
                    and latest['files']['current'] == committed['files']['current']):
                notify(latest)
        except Exception:
            import logging
            logging.getLogger(__name__).exception("Optional daily score observation receipt unavailable")
