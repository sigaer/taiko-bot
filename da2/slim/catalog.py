"""Song/chart current-state projection for the six-table slim model.

The functions here are also used by the one-time migration.  They never read
the old catalog.dataset rows at runtime; callers pass parsed documents and the
repository reads da2_slim.song/chart/song_external_id directly.
"""

from __future__ import annotations

import csv
import io
import json
from collections import defaultdict
from decimal import Decimal
from hashlib import sha256

import orjson
from psycopg2.extras import Json

LEGACY = "legacy"
OURTAIKO = "ourtaiko"
NIJIIRO = "nijiiro"
OFFICIAL = "official"

CHART_ARRAYS = ("max_combo", "roll_times", "roll_time", "balloons", "balloon_num")
SONG_EXCLUDED = frozenset(
    {
        "id",
        "song_name",
        "song_name_jp",
        "legacy_ids",
        "ourtaiko_ids",
        "official_id",
        "nijiiro_id",
        "ourtaiko_difficulties",
        "level_1",
        "level_2",
        "level_3",
        "level_4",
        "level_5",
        *CHART_ARRAYS,
    }
)
DIFFICULTY_COURSE = {"hard": 3, "oni": 4, "edit": 5, "ura": 5}


def integer(value):
    if isinstance(value, bool):
        raise ValueError("boolean is not an integer")
    if type(value) is int:
        return value
    if isinstance(value, str) and value.strip().isascii() and value.strip().isdigit():
        return int(value.strip())
    raise ValueError("not an integer")


def optional_integer(value):
    try:
        return integer(value)
    except (ValueError, TypeError):
        return None


def star(value):
    number = optional_integer(value)
    return number if number is not None and 1 <= number <= 10 else None


def at(values, course):
    return values[course - 1] if isinstance(values, list) and len(values) >= course else None


def _title(value):
    return value.strip() if isinstance(value, str) else ""


def _external(values):
    if isinstance(values, (list, tuple)):
        for value in values:
            if value is None or isinstance(value, (dict, list)) or isinstance(value, bool):
                continue
            text = str(value).strip()
            if text:
                yield text
    elif values is not None and not isinstance(values, (dict, bool)):
        text = str(values).strip()
        if text:
            yield text


CONSTANT_FIELDS = (
    "sub_constant_1",
    "main_constant",
    "sub_constant_2",
    "stamina",
    "handspeed",
    "burst",
    "complex",
    "rhythm",
)


def _constants_csv(text):
    """Return {(song_id, course): constants} for the published V2 rows."""
    if isinstance(text, bytes):
        text = text.decode("utf-8-sig")
    if isinstance(text, list):
        rows = text
    else:
        rows = list(csv.reader(io.StringIO(text or "", newline="")))
    if not rows:
        return {}
    header = rows[0]
    try:
        columns = {name: index for index, name in enumerate(header)}
        id_at = columns["id"]
        difficulty_at = columns["difficulty"]
        notes_at = columns["totalNotes"]
        main_at = columns["main_constant"]
    except (KeyError, TypeError):
        return {}
    result = {}
    for row in rows[1:]:
        if len(row) <= max(id_at, difficulty_at, notes_at, main_at):
            continue
        try:
            song_id = int(row[id_at])
        except (TypeError, ValueError):
            continue
        course = DIFFICULTY_COURSE.get(str(row[difficulty_at]).strip().lower())
        if not course:
            continue
        values = {}
        for name in CONSTANT_FIELDS:
            index = columns.get(name)
            try:
                value = float(row[index]) if index is not None and index < len(row) and row[index].strip() else None
            except (TypeError, ValueError):
                value = None
            values[name] = value
        try:
            notes = int(row[notes_at])
        except (TypeError, ValueError):
            notes = None
        if values["main_constant"] is not None or notes is not None:
            values["total_notes"] = notes if notes is not None and notes >= 0 else None
            result[(song_id, course)] = values
    return result


def project(songs, *, constants=None, raw_songs=None, ourtaiko_charts=None, aliases=None):
    """Project a merged song document into six-table rows.

    ``songs`` and ``raw_songs`` are the parsed public documents.  ``constants``
    may be CSV text/rows or an already parsed result of :func:`_constants_csv`.
    ``aliases`` is the legacy-id map from catalog.song_alias when available.
    The function reports ambiguous identities instead of guessing.
    """
    if not isinstance(songs, list) or not songs:
        raise ValueError("empty catalog")
    if constants is None:
        constants = {}
    elif not isinstance(constants, dict):
        constants = _constants_csv(constants)
    raw_by_id = {}
    if isinstance(raw_songs, list):
        for row in raw_songs:
            try:
                raw_by_id[integer(row["id"])] = row
            except (KeyError, TypeError, ValueError):
                continue
    aliases = aliases or {}
    song_rows = {}
    chart_rows = {}
    external = {}
    conflicts = []
    invalid = []
    ourtaiko_entries = defaultdict(list)
    per_song = defaultdict(list)
    for song in songs:
        try:
            sid = integer(song["id"])
        except (KeyError, TypeError, ValueError):
            invalid.append({"reason": "invalid_song_id", "value": song.get("id") if isinstance(song, dict) else None})
            continue
        if sid in song_rows:
            raise ValueError("duplicate catalog ID")
        title = _title(song.get("song_name")) or _title(song.get("song_name_jp"))
        if not title:
            invalid.append({"reason": "missing_title", "song_id": sid})
            continue
        title_jp = _title(song.get("song_name_jp"))
        extra = {key: value for key, value in song.items() if key not in SONG_EXCLUDED}
        song_rows[sid] = {
            "id": sid,
            "title": title,
            "title_jp": title_jp or None,
            "extra": extra,
        }
        raw = raw_by_id.get(sid, {})
        entries = []
        for item in song.get("ourtaiko_difficulties") or []:
            if not isinstance(item, dict):
                continue
            course = optional_integer(item.get("difficulty"))
            level = star(item.get("level"))
            side = str(item.get("side", "single")).lower()
            if course in (1, 2, 3, 4, 5) and level and side in ("single", "p1", "p2"):
                entry = {"difficulty": course, "level": level, "side": side}
                entries.append(entry)
                ourtaiko_entries[(sid, course, side)].append(entry)
        levels = {}
        for course in range(1, 6):
            levels[course] = star(song.get(f"level_{course}"))
        # level_N is the authoritative single-player course. OurTaiko entries
        # only create a single chart when the main level is absent.
        for course in range(1, 6):
            if levels[course]:
                key = (sid, course, "single")
                chart_rows[key] = {
                    "song_id": sid,
                    "course": course,
                    "side": "single",
                    "stars": levels[course],
                    "extra": {},
                }
                per_song[sid].append(key)
        for entry in entries:
            key = (sid, entry["difficulty"], entry["side"])
            if key not in chart_rows:
                chart_rows[key] = {
                    "song_id": sid,
                    "course": entry["difficulty"],
                    "side": entry["side"],
                    "stars": entry["level"],
                    "extra": {},
                }
                per_song[sid].append(key)
        # Chart-level arrays and source evidence stay on their own chart.
        for key in per_song[sid]:
            row = chart_rows[key]
            course = key[1]
            extra_chart = row["extra"]
            for name in CHART_ARRAYS:
                if name in song:
                    extra_chart[name] = at(song[name], course)
            if raw:
                extra_chart["source_stars"] = raw.get(f"level_{course}")
            matched = ourtaiko_entries.get(key)
            if matched:
                extra_chart["ourtaiko_difficulty"] = matched[0] if len(matched) == 1 else matched
            constant = constants.get((sid, course)) or {}
            main = constant.get("main_constant")
            v2_notes = constant.get("total_notes")
            max_combo = extra_chart.get("max_combo")
            notes = optional_integer(max_combo) if key[2] == "single" else None
            if (notes is None or notes <= 0) and key[2] == "single":
                notes = v2_notes
            row["notes"] = notes if notes is not None and notes >= 0 else None
            row["rating_constant"] = main if key[2] == "single" else None
        # External identities. Legacy mappings are validated by the caller too.
        definitions = (
            (LEGACY, _external(song.get("legacy_ids"))),
            (OURTAIKO, _external(song.get("ourtaiko_ids"))),
            (NIJIIRO, _external(song.get("nijiiro_id"))),
            (OFFICIAL, _external(song.get("official_id"))),
        )
        for namespace, values in definitions:
            for value in values:
                key = (namespace, value)
                existing = external.get(key)
                if existing is not None and existing != sid:
                    conflicts.append(
                        {"namespace": namespace, "external_id": value,
                         "first_song_id": existing, "second_song_id": sid}
                    )
                    continue
                external[key] = sid
    if aliases:
        for old, current in aliases.items():
            try:
                old_id, current_id = integer(old), integer(current)
            except (TypeError, ValueError):
                invalid.append({"reason": "invalid_alias", "legacy_id": str(old)})
                continue
            if current_id not in song_rows:
                conflicts.append(
                    {"namespace": LEGACY, "external_id": str(old_id),
                     "first_song_id": current_id, "second_song_id": None}
                )
                continue
            key = (LEGACY, str(old_id))
            existing = external.get(key)
            if existing is not None and existing != current_id:
                conflicts.append(
                    {"namespace": LEGACY, "external_id": str(old_id),
                     "first_song_id": existing, "second_song_id": current_id}
                )
                continue
            external[key] = current_id
    # Attach OurTaiko chart/level resource IDs by submission and natural chart key.
    if ourtaiko_charts:
        by_submission = {}
        for sid, row in song_rows.items():
            for value in _external(row["extra"].get("ourtaiko_ids")):
                by_submission[value] = sid
        # ourtaiko_ids was removed from extra above; rebuild from external map.
        for (namespace, value), sid in external.items():
            if namespace == OURTAIKO:
                by_submission[value] = sid
        by_nijiiro = {}
        for (namespace, value), sid in external.items():
            if namespace == NIJIIRO:
                try:
                    by_nijiiro[int(value)] = sid
                except ValueError:
                    pass
        for submission in ourtaiko_charts:
            if not isinstance(submission, dict):
                continue
            sid = by_submission.get(str(submission.get("id")))
            if sid is None:
                rainbow = optional_integer(submission.get("nijiiroId"))
                if rainbow is not None:
                    sid = by_nijiiro.get(rainbow)
            if sid is None:
                continue
            for difficulty in submission.get("difficulties") or []:
                if not isinstance(difficulty, dict):
                    continue
                course = DIFFICULTY_COURSE.get(str(difficulty.get("course", "")).strip().lower())
                level = star(difficulty.get("level"))
                side = str(difficulty.get("side", "single")).lower()
                if course is None or level is None or side not in ("single", "p1", "p2"):
                    continue
                row = chart_rows.get((sid, course, side))
                if row is None:
                    continue
                mapping = {
                    "submission_id": str(submission.get("id")),
                    "difficulty_id": difficulty.get("id"),
                    "chart_hash": difficulty.get("chartHash"),
                    "course": difficulty.get("course"),
                    "level": difficulty.get("level"),
                    "side": side,
                    "has_files": submission.get("hasFiles"),
                    "wave": submission.get("wave"),
                    "tja_name": submission.get("tjaName"),
                    "audio_name": submission.get("audioName"),
                }
                row["extra"].setdefault("ourtaiko", []).append(mapping)
    # Remove accidental self-mappings and return stable order.
    conflicted_keys = {(item["namespace"], item["external_id"]) for item in conflicts}
    external = {key: value for key, value in external.items() if key not in conflicted_keys}
    external_rows = sorted(
        ((namespace, value, sid) for (namespace, value), sid in external.items() if sid is not None),
        key=lambda row: (row[0], row[1]),
    )
    return {
        "songs": [song_rows[sid] for sid in sorted(song_rows)],
        "charts": [chart_rows[key] for key in sorted(chart_rows)],
        "external_ids": external_rows,
        "legacy_map": {int(value): sid for (namespace, value), sid in external.items()
                       if namespace == LEGACY and value.isascii() and value.isdigit()},
        "conflicts": conflicts,
        "invalid": invalid,
    }


def _extra(text):
    # About twenty thousand documents per read: the default per-row json.loads
    # typecaster was a third of the catalogue load.
    return (orjson.loads(text) if text else None) or {}


def catalogue_rows(cursor, song_ids=None):
    """Read the current merged and raw-compatible public song documents."""
    where, args = "", []
    if song_ids is not None:
        ids = [int(value) for value in song_ids]
        if not ids:
            return [], []
        where = " WHERE id = ANY(%s)"
        args = [ids]
    cursor.execute(f"SELECT id,title,title_jp,extra::text FROM da2_slim.song{where} ORDER BY id", args)
    songs = {}
    for sid, title, title_jp, extra in cursor:
        row = _extra(extra)
        row.update({"id": sid, "song_name": title, "song_name_jp": title_jp or ""})
        songs[sid] = row
    cursor.execute(
        "SELECT id,song_id,course,side,stars,notes,rating_constant,extra::text "
        "FROM da2_slim.chart" + (" WHERE song_id=ANY(%s)" if song_ids is not None else "") +
        " ORDER BY song_id,course,side",
        args,
    )
    charts = defaultdict(list)
    for chart_id, song_id, course, side, stars, notes, rating, extra in cursor:
        extra = _extra(extra)
        if extra.get("catalog_active") is False:
            continue
        charts[song_id].append(
            {
                "id": chart_id, "song_id": song_id, "course": course, "side": side,
                "stars": stars, "notes": notes, "rating_constant": rating, "extra": extra,
            }
        )
    cursor.execute(
        "SELECT namespace,external_id,song_id FROM da2_slim.song_external_id"
        + (" WHERE song_id=ANY(%s)" if song_ids is not None else "") +
        " ORDER BY namespace,external_id", args,
    )
    identities = defaultdict(list)
    for namespace, external_id, song_id in cursor:
        identities[song_id].append((namespace, external_id))
    merged, raw = [], []
    for sid in sorted(songs):
        base = songs[sid]
        single = {c["course"]: c for c in charts.get(sid, []) if c["side"] == "single"}
        arrays = {name: [] for name in CHART_ARRAYS}
        levels = {}
        for course in range(1, 6):
            chart = single.get(course)
            levels[course] = chart["stars"] if chart else "-"
            for name in CHART_ARRAYS:
                value = chart["extra"].get(name) if chart else None
                if name == "max_combo" and chart is not None and value is None:
                    value = chart["notes"] if chart["notes"] is not None else "-"
                if chart is None and name == "max_combo":
                    value = "-"
                arrays[name].append(value)
        row = dict(base)
        for course in range(1, 6):
            row[f"level_{course}"] = levels[course]
        for name in CHART_ARRAYS:
            if name != "max_combo" and all(value is None for value in arrays[name]):
                row[name] = None
            else:
                row[name] = arrays[name]
        diffs = []
        for chart in charts.get(sid, []):
            entry = chart["extra"].get("ourtaiko_difficulty")
            if entry is not None:
                if isinstance(entry, list):
                    diffs.extend(entry)
                else:
                    diffs.append(entry)
        if diffs:
            row["ourtaiko_difficulties"] = sorted(
                diffs, key=lambda item: (item.get("difficulty", 0), item.get("side", "single"))
            )
        ids = identities.get(sid, [])
        by_namespace = defaultdict(list)
        for namespace, value in ids:
            by_namespace[namespace].append(value)
        legacy_values = sorted(
            (int(value) for value in by_namespace.get(LEGACY, []) if value.isascii() and value.isdigit())
        )
        if legacy_values:
            row["legacy_ids"] = legacy_values
        row["ourtaiko_ids"] = list(by_namespace.get(OURTAIKO, []))
        if by_namespace.get(OFFICIAL):
            row["official_id"] = by_namespace[OFFICIAL][0]
        else:
            row["official_id"] = ""
        nijiiro = by_namespace.get(NIJIIRO, [])
        if nijiiro:
            try:
                row["nijiiro_id"] = int(nijiiro[0])
            except ValueError:
                pass
        else:
            row["nijiiro_id"] = None
        merged.append(row)
        raw_row = dict(row)
        raw_row.pop("ourtaiko_difficulties", None)
        raw_row.pop("arcade_availability", None)
        for course in range(1, 6):
            chart = single.get(course)
            raw_value = chart["extra"].get("source_stars") if chart else None
            raw_row[f"level_{course}"] = raw_value if raw_value is not None else "-"
        raw.append(raw_row)
    return merged, raw


def legacy_map(cursor):
    cursor.execute(
        "SELECT external_id,song_id FROM da2_slim.song_external_id WHERE namespace=%s", (LEGACY,)
    )
    result = {}
    for external_id, song_id in cursor:
        if external_id.isascii() and external_id.isdigit():
            result[int(external_id)] = song_id
    return result


def resolve_song(cursor, value):
    """Resolve a score's song number through legacy IDs, then the canonical ID."""
    text = str(value).strip()
    try:
        number = int(text)
    except (TypeError, ValueError):
        return None
    cursor.execute(
        "SELECT song_id FROM da2_slim.song_external_id WHERE namespace=%s AND external_id=%s",
        (LEGACY, str(number)),
    )
    row = cursor.fetchone()
    if row:
        return row[0]
    cursor.execute("SELECT id FROM da2_slim.song WHERE id=%s", (number,))
    row = cursor.fetchone()
    return row[0] if row else None


def chart_lookup(cursor, song_ids=None):
    """Return {(song_id, course, side): chart_id} for active charts."""
    args = []
    query = "SELECT id,song_id,course,side,extra FROM da2_slim.chart"
    if song_ids is not None:
        ids = [int(value) for value in song_ids]
        if not ids:
            return {}
        query += " WHERE song_id=ANY(%s)"
        args = [ids]
    cursor.execute(query, args)
    return {
        (song_id, course, side): chart_id
        for chart_id, song_id, course, side, extra in cursor
        if (extra or {}).get("catalog_active") is not False
    }


def upsert(cursor, songs, *, constants=None, raw_songs=None, ourtaiko_charts=None,
           aliases=None, allowed_conflicts=("official",)):
    """Apply one current catalog document without changing stable song/chart IDs."""
    parsed_constants = {} if constants is None else (
        constants if isinstance(constants, dict) else _constants_csv(constants)
    )
    projected = project(
        songs, constants=parsed_constants, raw_songs=raw_songs,
        ourtaiko_charts=ourtaiko_charts, aliases=aliases,
    )
    fatal = [item for item in projected["conflicts"] if item.get("namespace") not in allowed_conflicts]
    if fatal:
        raise ValueError("catalog identity conflict: " + json.dumps(projected["conflicts"][:5], ensure_ascii=False))
    if projected["invalid"]:
        raise ValueError("invalid catalog rows: " + json.dumps(projected["invalid"][:5], ensure_ascii=False))
    song_ids = [row["id"] for row in projected["songs"]]
    cursor.execute("SELECT id FROM da2_slim.song WHERE NOT (id=ANY(%s))", (song_ids,))
    missing = [row[0] for row in cursor]
    if missing:
        raise ValueError("existing song IDs disappeared from publication: " + json.dumps(missing[:20]))
    cursor.execute(
        "SELECT id,title,title_jp,extra FROM da2_slim.song WHERE id=ANY(%s)", (song_ids,)
    )
    existing_songs = {row[0]: (row[1], row[2], row[3] or {}) for row in cursor}
    # Upsert songs.
    for row in projected["songs"]:
        prior = existing_songs.get(row["id"])
        if prior and prior == (row["title"], row["title_jp"], row["extra"]):
            continue
        cursor.execute(
            """INSERT INTO da2_slim.song(id,title,title_jp,extra) VALUES (%s,%s,%s,%s)
               ON CONFLICT(id) DO UPDATE SET title=EXCLUDED.title,title_jp=EXCLUDED.title_jp,
                 extra=EXCLUDED.extra""",
            (row["id"], row["title"], row["title_jp"], Json(row["extra"])),
        )
    # Upsert charts and retain old rows referenced by scores.
    existing = {}
    cursor.execute(
        "SELECT id,song_id,course,side,stars,notes,rating_constant,extra "
        "FROM da2_slim.chart WHERE song_id=ANY(%s)", (song_ids,)
    )
    for chart_id, song_id, course, side, stars, notes, rating, extra in cursor:
        existing[(song_id, course, side)] = (chart_id, stars, notes, rating, extra or {})
    desired = {(row["song_id"], row["course"], row["side"]): row for row in projected["charts"]}
    for key, row in sorted(desired.items()):
        extra = Json(row["extra"])
        if key in existing:
            chart_id, old_stars, old_notes, old_rating, old_extra = existing[key]
            same_rating = (
                old_rating is None and row["rating_constant"] is None
                or old_rating is not None and row["rating_constant"] is not None
                and Decimal(str(old_rating)) == Decimal(str(row["rating_constant"]))
            )
            if (old_stars == row["stars"] and old_notes == row["notes"]
                    and same_rating and old_extra == row["extra"]):
                continue
            cursor.execute(
                """UPDATE da2_slim.chart SET stars=%s,notes=%s,rating_constant=%s,extra=%s
                   WHERE id=%s""",
                (row["stars"], row["notes"], row["rating_constant"], extra, chart_id),
            )
        else:
            cursor.execute(
                """INSERT INTO da2_slim.chart(song_id,course,side,stars,notes,rating_constant,extra)
                   VALUES (%s,%s,%s,%s,%s,%s,%s)""",
                (row["song_id"], row["course"], row["side"], row["stars"], row["notes"],
                 row["rating_constant"], extra),
            )
    removed = [(sid, course, side, info[0]) for (sid, course, side), info in existing.items()
               if (sid, course, side) not in desired]
    if removed:
        cursor.execute("SELECT DISTINCT chart_id FROM da2_slim.chart_score WHERE chart_id=ANY(%s)",
                       ([chart_id for _, _, _, chart_id in removed],))
        referenced = {row[0] for row in cursor}
        for sid, course, side, chart_id in removed:
            if chart_id in referenced:
                cursor.execute(
                    "UPDATE da2_slim.chart SET extra=jsonb_set(extra,'{catalog_active}',to_jsonb(false),true) WHERE id=%s",
                    (chart_id,),
                )
            else:
                cursor.execute("DELETE FROM da2_slim.chart WHERE id=%s", (chart_id,))
    from .. import catalog_store
    catalog_store.write_chart_constants(cursor, song_ids, parsed_constants)
    # External identities are a complete per-song set. Return an explicit conflict
    # rather than moving an identifier between songs.
    desired_ids = {(namespace, value, sid) for namespace, value, sid in projected["external_ids"]}
    cursor.execute(
        "SELECT namespace,external_id,song_id FROM da2_slim.song_external_id "
        "WHERE song_id=ANY(%s)", (song_ids,)
    )
    existing_ids = set(cursor.fetchall())
    if existing_ids == desired_ids:
        return projected
    if desired_ids:
        ordered = sorted(desired_ids)
        cursor.execute(
            """SELECT e.namespace,e.external_id,e.song_id
               FROM da2_slim.song_external_id e
               JOIN unnest(%s::text[],%s::text[]) AS d(namespace,external_id)
                 ON e.namespace=d.namespace AND e.external_id=d.external_id
               WHERE NOT (e.song_id=ANY(%s))""",
            ([row[0] for row in ordered], [row[1] for row in ordered], song_ids),
        )
        foreign = cursor.fetchall()
        if foreign:
            raise ValueError("external ID owned by another song: " + json.dumps(foreign[:20]))
    cursor.execute("DELETE FROM da2_slim.song_external_id WHERE song_id=ANY(%s)", (song_ids,))
    for namespace, value, sid in sorted(desired_ids):
        cursor.execute(
            """INSERT INTO da2_slim.song_external_id(namespace,external_id,song_id)
               VALUES (%s,%s,%s)
               ON CONFLICT(namespace,external_id) DO UPDATE SET song_id=EXCLUDED.song_id""",
            (namespace, value, sid),
        )
    return projected


def fingerprint(songs):
    """Stable cache fingerprint for the song/chart core, not a storage version."""
    encoded = json.dumps(songs, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    return "sha256:" + sha256(encoded).hexdigest()


def revision_digest(songs, raw):
    merged = json.dumps(songs, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    raw_text = json.dumps(raw, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return "sha256:" + sha256((merged + "\0" + raw_text).encode()).hexdigest()


def core_revision(cursor):
    songs, raw = catalogue_rows(cursor)
    return revision_digest(songs, raw)
