"""Score row projection shared by migration and the runtime repository."""

from __future__ import annotations

import json
from datetime import datetime

from .catalog import chart_lookup, integer, legacy_map, optional_integer

METRICS = (
    "high_score",
    "good_cnt",
    "ok_cnt",
    "ng_cnt",
    "combo_cnt",
    "pound_cnt",
    "best_score_rank",
    "stage_cnt",
    "clear_cnt",
    "full_combo_cnt",
    "dondaful_combo_cnt",
)
_STANDARD = frozenset({"song_no", "level", "side", *METRICS})


def _bigint(value):
    return type(value) is int and -(2**63) <= value < 2**63


def score_key(row):
    """The existing verified identity-collision ordering (best real attempt)."""
    def number(key):
        try:
            return float(row.get(key) or 0)
        except (TypeError, ValueError):
            return 0

    return (
        number("high_score"),
        number("dondaful_combo_cnt"),
        number("full_combo_cnt"),
        number("clear_cnt"),
        number("good_cnt"),
        -number("bad_cnt"),
        number("play_cnt"),
    )


def canonical_bytes(document):
    return json.dumps(
        document, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")


def kind(document):
    if not isinstance(document, dict):
        return "unknown"
    meta = document.get("_meta")
    if isinstance(meta, dict) and isinstance(meta.get("full"), bool):
        return "full" if meta["full"] else "delta"
    return "unknown"


def source_extra(document, *, current_present=True, writer_source=None, source_account=None,
                 storage_kind=None):
    """Keep/profile/achievement plus named source attributes, never score rows."""
    document = document if isinstance(document, dict) else {}
    extra = {
        "profile": document.get("profile"),
        "achievement": document.get("achievement"),
        "dojo": document.get("dojo"),
        "meta": document.get("_meta"),
        "root": {
            key: value for key, value in document.items()
            if key not in ("profile", "achievement", "dojo", "_meta", "songs", "songs_removed")
        },
        "current_present": bool(current_present),
    }
    if writer_source is not None:
        extra["writer_source"] = writer_source
    if source_account is not None:
        extra["source_account"] = source_account
    if storage_kind is not None:
        extra["storage_kind"] = storage_kind
    return extra


def _resolve_song(song_no, legacy, songs):
    try:
        number = integer(song_no)
    except (TypeError, ValueError):
        return None
    if number in legacy:
        return legacy[number]
    return number if number in songs else None


def project_rows(cursor, document, *, legacy=None, songs=None, charts=None):
    """Project current score rows into chart_score tuples and report unmapped rows.

    ``document`` is the source's parsed observation.  The caller owns the
    transaction and the source lock.
    """
    if not isinstance(document, dict) or not isinstance(document.get("songs"), list):
        raise ValueError("current score has no song array")
    if document.get("songs_removed"):
        raise ValueError("current score contains removals; use a delta writer")
    legacy = legacy_map(cursor) if legacy is None else legacy
    if songs is None:
        cursor.execute("SELECT id FROM da2_slim.song")
        songs = {row[0] for row in cursor}
    else:
        songs = set(songs)
    chosen = {}
    duplicates = set()
    unmapped = []
    anomalies = []
    for index, row in enumerate(document["songs"]):
        if not isinstance(row, dict):
            unmapped.append({"index": index, "reason": "non_object_score"})
            continue
        song_id = _resolve_song(row.get("song_no"), legacy, songs)
        try:
            course = integer(row.get("level"))
        except (TypeError, ValueError):
            course = None
        side = str(row.get("side", "single")).lower()
        if song_id is None or course not in range(1, 6) or side not in ("single", "p1", "p2"):
            unmapped.append(
                {"index": index, "song_no": row.get("song_no"), "level": row.get("level"),
                 "side": row.get("side"), "reason": "invalid_song_or_course"}
            )
            continue
        key = (song_id, course, side)
        prior = chosen.get(key)
        if prior is not None:
            duplicates.add(key)
            if score_key(prior[1]) >= score_key(row):
                continue
        chosen[key] = (index, row)
    if charts is None:
        charts = chart_lookup(cursor, sorted({key[0] for key in chosen}))
    tuples = []
    for key in sorted(chosen):
        index, row = chosen[key]
        chart_id = charts.get(key)
        if chart_id is None:
            unmapped.append(
                {"index": index, "song_no": row.get("song_no"), "level": row.get("level"),
                 "side": row.get("side"), "reason": "missing_catalog_chart"}
            )
            continue
        values = []
        extra = {}
        for name in METRICS:
            value = row.get(name)
            if value is None or _bigint(value):
                values.append(value)
            else:
                values.append(None)
                extra[name] = value
                anomalies.append({"index": index, "field": name, "reason": "non_integer_metric"})
        for name, value in row.items():
            if name in _STANDARD:
                continue
            if name == "song_name" and value is None:
                continue
            extra[name] = value
        # Keep the normal best-row projection. An ambiguous input cannot
        # establish a new play or an independent cohort observation.
        if key in duplicates:
            extra['_duplicate_chart'] = True
        tuples.append((chart_id, *values, extra))
    return tuples, unmapped, anomalies


def document_from_state(extra, rows):
    """Build the current API document from source extras and chart rows.

    ``rows`` yields song_id, course, side, METRICS in order and the extra
    object. Only the output dictionaries survive each cursor iteration.
    """
    if not isinstance(extra, dict) or not extra.get("current_present", False):
        return None
    document = dict(extra.get("root") or {})
    for key, source_key in (("profile", "profile"), ("achievement", "achievement"),
                            ("dojo", "dojo"), ("_meta", "meta")):
        if source_key in extra:
            document[key] = extra[source_key]
    songs = []
    for row in rows:
        item = {"song_no": row[0], "level": row[1]}
        item.update(zip(METRICS, row[3:-1], strict=True))
        if row[2] != "single":
            item["side"] = row[2]
        if row[-1]:
            item.update(row[-1])
        songs.append(item)
    document["songs"] = songs
    return document


def projection_matches(cursor, submitted, live):
    """An identical pull can reveal a newly catalogued or rekeyed chart.

    The common case has one projected row per submitted row, with the same
    numeric IDs. Only a missing, aliased or collapsed row needs another
    catalog lookup. Compare the actual winners, including conflict markers.
    """
    rows = submitted["songs"]
    current = live["songs"]
    numbers = {optional_integer(row.get("song_no")) for row in rows if isinstance(row, dict)}
    if len(rows) == len(current) and numbers == {row["song_no"] for row in current}:
        return True
    legacy = legacy_map(cursor)
    ids = {legacy.get(n, n) for n in numbers if n is not None}
    charts = chart_lookup(cursor, ids)
    mapped, _, _ = project_rows(cursor, submitted, legacy=legacy, songs=ids, charts=charts)
    keys = {chart_id: key for key, chart_id in charts.items()}
    projected = document_from_state(
        {"current_present": True}, ((*keys[row[0]], *row[1:]) for row in mapped))
    return canonical_bytes(projected["songs"]) == canonical_bytes(current)


def observation_time(value):
    """Only a timestamp with an explicit timezone is a verified observation time."""
    if not isinstance(value, str):
        return None
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return stamp if stamp.tzinfo is not None else None
