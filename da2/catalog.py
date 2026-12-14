"""One immutable public catalog revision per run, independent from player data."""

import csv
from functools import lru_cache
from hashlib import sha256
import io
import json
from pathlib import Path
from .runtime import run_id, session

FILES = (
    "song_data.json",
    "song_data_raw.json",
    "rating_structured_with_ids.json",
    "taiko_goku_onis.json",
    "constants_id_v2.csv",
)


OPTIONAL = ("song_alias.json", "song_score.json", "taiko_goku_all_levels_stream.json")


SUPPLEMENTS = ("song_difficulty.json", "music_donda_list.json", "grade_dojo_nijiiro_2025_simple.json",
               "grade_dojo_nijiiro_2026_simple.json",
               "grade_dojo_nijiiro_history_simple.json", "region_map.json", "city.json", "tja_note_counts.json",
               "twso_data.json", "analyze_result_filtered.json", "branch_audio_manifest.json", "progress-options-v1",
               "title_catalog_cache.json", "title_song_relations.json", "title_wikitable.json", "title_wikitable_cn.json")


def enabled(path):
    return bool(run_id() and Path(path).name in FILES + OPTIONAL + SUPPLEMENTS)


def _items(name, raw):
    if name == FILES[4]:
        for i, row in enumerate(csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""))):
            yield None, row[0] if i and row else None, row[2] if i and len(row) > 2 else None, row
        return
    data = json.loads(raw)
    if name == FILES[2]:
        root = data.pop("songs")
        yield None, None, None, data
        for key, row in root.items():
            yield key, row.get("id"), row.get("level"), row
    else:
        for row in data:
            yield None, row.get("id"), row.get("level"), row


def seed(conn, run_id, files):
    from .db import transaction, install, SQL
    from .engine import copy_rows
    from .runtime import activate
    from taiko_bot.catalog_identity import identity_map

    if not set(FILES) <= set(files) <= set(FILES + OPTIONAL):
        raise ValueError("incomplete catalog revision")
    digest = sha256()
    for name, raw in sorted(files.items()):
        if name in OPTIONAL:
            continue
        digest.update(name.encode() + b"\0" + sha256(raw).digest())
    version = "sha256:" + digest.hexdigest()
    install(conn, "catalog", SQL / "catalog.sql")
    activate(conn, "catalog", run_id)
    with transaction(conn, "catalog", "loader") as cur:
        cur.execute(
            "INSERT INTO catalog.release(run_id,revision) VALUES(%s,%s) ON CONFLICT DO NOTHING",
            (run_id, version),
        )
        if not cur.rowcount:
            cur.execute("SELECT revision FROM catalog.release WHERE run_id=%s", (run_id,))
            if cur.fetchone() != (version,):
                raise ValueError("immutable catalog revision changed")
            cur.execute("SELECT name,digest FROM catalog.dataset WHERE run_id=%s", (run_id,))
            if dict(cur.fetchall()) != {k: sha256(v).hexdigest() for k, v in files.items()}:
                raise ValueError("immutable dataset changed")
            return version
        for name, raw in files.items():
            items = list(_items(name, raw))
            cur.execute(
                "INSERT INTO catalog.dataset VALUES(%s,%s,%s,%s,%s,%s)",
                (run_id, name, sha256(raw).hexdigest(), len(raw), len(items), raw),
            )
            copy_rows(
                cur,
                "catalog.item",
                (run_id, name),
                (
                    (i, k, s, level, json.dumps(row, ensure_ascii=False, allow_nan=False))
                    for i, (k, s, level, row) in enumerate(items)
                ),
            )
            cur.execute(
                "SELECT attributes FROM catalog.item WHERE run_id=%s AND name=%s ORDER BY ordinal",
                (run_id, name),
            )
            if [r[0] for r in cur] != [item[-1] for item in items]:
                raise ValueError("catalog roundtrip mismatch")
        aliases = identity_map(json.loads(files[FILES[0]]))
        copy_rows(cur, "catalog.song_alias", (run_id,), aliases.items())
    return version


def revision():
    with session("catalog", readonly=True) as cur:
        cur.execute("SELECT revision FROM catalog.release WHERE run_id=%s", (run_id(),))
        result = cur.fetchone()
        if not result:
            raise ValueError("catalog is not active")
        return result[0]


def aliases():
    with session("catalog", readonly=True) as cur:
        cur.execute("SELECT legacy_id,current_id FROM catalog.song_alias WHERE run_id=%s", (run_id(),))
        return dict(cur.fetchall())


def stamp(path):
    name = Path(path).name
    with session("catalog", readonly=True) as cur:
        cur.execute("SELECT digest FROM catalog.dataset WHERE run_id=%s AND name=%s", (run_id(), name))
        row = cur.fetchone()
        if not row:
            raise KeyError("unavailable PostgreSQL catalog dataset")
        return run_id(), name, row[0]


@lru_cache(maxsize=8)
def _read(run, name, digest):
    with session("catalog", readonly=True) as cur:
        cur.execute(
            """SELECT external_key,attributes FROM catalog.item WHERE run_id=%s AND name=%s
                       ORDER BY ordinal""",
            (run, name),
        )
        rows = cur.fetchall()
    if name in SUPPLEMENTS:
        row, = rows
        return row[1]
    if name == FILES[2]:
        return {**rows[0][1], "songs": dict(rows[1:])}
    if name == FILES[4]:
        stream = io.StringIO(newline="")
        csv.writer(stream).writerows(row for _, row in rows)
        return stream.getvalue()
    return [row for _, row in rows]


def read(path):
    return _read(*stamp(path))


def songs():
    return read(FILES[0])


def raw_songs():
    return read(FILES[1])
