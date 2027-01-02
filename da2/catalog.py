"""One immutable public catalog revision per run, independent from player data."""

import csv
from functools import lru_cache
from hashlib import sha256
import io
import json
from pathlib import Path
from .runtime import run_id, session
from .slim import catalog as slim_catalog

FILES = (
    "song_data.json",
    "song_data_raw.json",
    "rating_structured_with_ids.json",
    "taiko_goku_onis.json",
    "constants_id_v2.csv",
)
SLIM_NAMES = (FILES[0], FILES[1])


OPTIONAL = ("song_alias.json", "song_score.json", "taiko_goku_all_levels_stream.json")


SUPPLEMENTS = ("ourtaiko_charts.json", "cn_song_positions.json", "arcade_map-v1", "song_difficulty.json", "music_donda_list.json", "grade_dojo_nijiiro_2025_simple.json",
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


def seed_revision(files):
    if not set(FILES) <= set(files) <= set(FILES + OPTIONAL):
        raise ValueError("incomplete catalog revision")
    digest = sha256()
    for name, raw in sorted(files.items()):
        if name in OPTIONAL:
            continue
        digest.update(name.encode() + b"\0" + sha256(raw).digest())
    return "sha256:" + digest.hexdigest()


def seed(conn, run_id, files):
    from .db import transaction, install, SQL
    from .engine import copy_rows
    from .runtime import activate
    from taiko_bot.catalog_identity import identity_map

    version = seed_revision(files)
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
            stored = dict(cur.fetchall())
            if stored != {k: sha256(v).hexdigest() for k, v in files.items() if k not in SLIM_NAMES}:
                raise ValueError("immutable dataset changed")
            return version
        for name, raw in files.items():
            if name in SLIM_NAMES:
                continue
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
        songs = json.loads(files[FILES[0]])
        slim_catalog.upsert(
            cur, songs,
            constants=files[FILES[4]].decode("utf-8-sig"),
            raw_songs=json.loads(files[FILES[1]]),
            aliases=identity_map(songs),
        )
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
        return slim_catalog.legacy_map(cur)


def release_stamps(paths, revision):
    """The same stamps for a release the caller has already read, and still checks at its own fences."""
    names = [Path(path).name for path in paths]
    if any(name not in SLIM_NAMES for name in names):
        raise ValueError("not derived from the release revision")
    return tuple((run_id(), name, sha256(f"slim:{name}:{revision}".encode()).hexdigest()) for name in names)


def stamps(paths):
    """Read both parts of the public search index in one statement."""
    run = run_id()
    names = [Path(path).name for path in paths]
    with session("catalog", readonly=True) as cur:
        revision_value = None
        if any(name in SLIM_NAMES or name in (FILES[2], FILES[4]) for name in names):
            cur.execute("SELECT revision FROM catalog.release WHERE run_id=%s", (run,))
            revision_value = cur.fetchone()[0]
        regular = [name for name in names if name not in SLIM_NAMES and name not in (FILES[2], FILES[4])]
        hashes = {}
        if regular:
            cur.execute("SELECT name,digest FROM da2_catalog.shared_dataset WHERE name=ANY(%s)", (regular,))
            hashes = dict(cur.fetchall())
        for name in names:
            if name in SLIM_NAMES:
                hashes[name] = sha256(f"slim:{name}:{revision_value}".encode()).hexdigest()
            elif name in (FILES[2], FILES[4]):
                hashes[name] = revision_value
    return tuple((run, name, hashes[name]) for name in names)


def stamp(path):
    name = Path(path).name
    with session("catalog", readonly=True) as cur:
        if name in SLIM_NAMES:
            cur.execute("SELECT revision FROM catalog.release WHERE run_id=%s", (run_id(),))
            row = cur.fetchone()
            if not row:
                raise ValueError(f"PostgreSQL catalog unavailable: {name}")
            return run_id(), name, sha256(f"slim:{name}:{row[0]}".encode()).hexdigest()
        if name in (FILES[2], FILES[4]):
            cur.execute("SELECT revision FROM catalog.release WHERE run_id=%s", (run_id(),))
            row = cur.fetchone()
            if not row:
                raise ValueError(f"PostgreSQL catalog unavailable: {name}")
            return run_id(), name, row[0]
        cur.execute("SELECT digest FROM da2_catalog.shared_dataset WHERE name=%s", (name,))
        row = cur.fetchone()
        if not row:
            raise ValueError(f"PostgreSQL catalog unavailable: {name}")
        return run_id(), name, row[0]


@lru_cache(maxsize=8)
def _read(run, name, digest):
    with session("catalog", readonly=True) as cur:
        if name == FILES[2]:
            from . import catalog_store
            return catalog_store.rating_document(cur)
        if name == FILES[4]:
            from . import catalog_store
            return catalog_store.constants_csv(cur)
        cur.execute(
            """SELECT d.row_count,i.ordinal,i.external_key,i.attributes
                 FROM da2_catalog.shared_dataset d JOIN da2_catalog.shared_item i USING(name)
                WHERE d.name=%s ORDER BY i.ordinal""",
            (name,),
        )
        rows = cur.fetchall()
    return _decode(name, rows)


def _decode(name, rows):
    """Never publish a partial revision, including a missing ordinal zero."""
    if not rows or len(rows) != rows[0][0] or any(row[1] != i for i, row in enumerate(rows)):
        raise ValueError(f"Incomplete PostgreSQL catalog: {name}")
    values = [row[3] for row in rows]
    if name in SUPPLEMENTS:
        if len(values) != 1 or not values[0]:
            raise ValueError(f"Empty PostgreSQL supplement: {name}")
        value = values[0]
        if name.startswith("grade_dojo_") and not value.get("grades" if "history" not in name else "versions"):
            raise ValueError(f"Invalid dojo catalog: {name}")
        return value
    if name == FILES[2]:
        songs = {row[2]: row[3] for row in rows[1:]}
        if not songs or None in songs or len(songs) != len(rows)-1 or not values[0].get("const_table", {}).get("const_to_score"):
            raise ValueError("Incomplete PostgreSQL rating catalog")
        return {**values[0], "songs": songs}
    if name == FILES[4]:
        if len(values) < 2:
            raise ValueError("Empty PostgreSQL V2 catalog")
        stream = io.StringIO(newline="")
        csv.writer(stream).writerows(values)
        return stream.getvalue()
    if name in FILES[:2]:
        ids = {int(song["id"]) for song in values}
        levels = {f"level_{level}" for level in range(1, 6)}
        if len(ids) != len(values) or any(
            str(song.get("shelf_status")) not in {"0", "1", "2"} or not levels.issubset(song)
            for song in values
        ):
            raise ValueError(f"Invalid PostgreSQL song catalog: {name}")
        if not any(str(song["shelf_status"]) == "0" for song in values):
            raise ValueError(f"No playable songs in PostgreSQL catalog: {name}")
    return values


def v2_snapshot():
    """Use the same typed, ordered projection as the constants API."""
    with session("catalog", readonly=True) as cur:
        cur.execute("SELECT revision FROM catalog.release WHERE run_id=%s", (run_id(),))
        row = cur.fetchone()
    if not row:
        raise ValueError("catalog is not active")
    return _v2_snapshot(run_id(), row[0])


@lru_cache(maxsize=2)
def _v2_snapshot(run, revision):
    import math
    import time
    from types import MappingProxyType
    from sakura_taiko_core.models.calculation import V2SongData
    from sakura_taiko_core.parser.v2_dataset import DIFFICULTY_MAP, IGNORED_SONG_IDS, V2DataSnapshot

    with session("catalog", readonly=True) as cur:
        cur.execute("""SELECT count(*) FROM da2_slim.chart
            WHERE side='single' AND course IN (3,4,5) AND rating_constant IS NOT NULL""")
        expected, = cur.fetchone()
        cur.execute("""
            SELECT c.song_id,
                   CASE c.course WHEN 3 THEN 'hard' WHEN 4 THEN 'oni' WHEN 5 THEN 'edit' END,
                   s.title,c.notes,
                   k.sub_constant_1::double precision,k.main_constant::double precision,
                   k.sub_constant_2::double precision,k.stamina::double precision,
                   k.handspeed::double precision,k.burst::double precision,
                   k.complex::double precision,k.rhythm::double precision
              FROM da2_slim.chart c
              JOIN da2_slim.song s ON s.id=c.song_id
              JOIN da2_catalog.chart_constant k ON k.chart_id=c.id
             WHERE c.side='single' AND c.course IN (3,4,5) AND c.rating_constant IS NOT NULL
             ORDER BY c.song_id,c.course""")
        rows = cur.fetchall()
    if not rows or len(rows) != expected:
        raise ValueError("Incomplete V2 catalog")
    charts = {}
    for song, difficulty, title, notes, *values in rows:
        level = DIFFICULTY_MAP.get(difficulty.strip().lower())
        if not level or (song, level) in charts or not all(map(math.isfinite, values)):
            raise ValueError("Invalid V2 chart")
        if song not in IGNORED_SONG_IDS:
            charts[song, level] = V2SongData(song, level, title.strip(), notes, *values)
    if not charts:
        raise ValueError("No playable V2 chart")
    return V2DataSnapshot(MappingProxyType(charts), revision, time.monotonic())


_slim_pair = None


def _slim_rows(run):
    """Both projections come from the same rows; read them once per release.

    A request that needs the merged and the raw catalogue would otherwise scan
    the three tables twice. The pair shares nested values and is read-only,
    like every other cached public catalogue.
    """
    global _slim_pair
    with session("catalog", readonly=True) as cur:
        cur.execute("SELECT revision FROM catalog.release WHERE run_id=%s", (run,))
        row = cur.fetchone()
        key = run, row[0] if row else None
        if _slim_pair is None or _slim_pair[0] != key:
            _slim_pair = key, slim_catalog.catalogue_rows(cur)
    return _slim_pair[1]


@lru_cache(maxsize=8)
def _slim_read(run, name, digest):
    merged, raw = _slim_rows(run)
    return raw if name == SLIM_NAMES[1] else merged


def read(path):
    key = stamp(path)
    if Path(path).name in SLIM_NAMES:
        return _slim_read(*key)
    return _read(*key)


def song(song_id):
    """Resolve numeric aliases without materializing the search index or the entire catalog."""
    with session("catalog", readonly=True) as cur:
        aliases = slim_catalog.legacy_map(cur)
        try:
            sid = int(song_id)
        except (TypeError, ValueError):
            return None
        sid = aliases.get(sid, sid)
        rows, _ = slim_catalog.catalogue_rows(cur, [sid])
        if len(rows) > 1:
            raise ValueError("Ambiguous song ID")
        return rows[0] if rows else None


def sheet_songs(song_ids):
    """CN and raw records for the offered charts, from a single catalog snapshot."""
    try:
        ids = sorted({int(value) for value in song_ids})
    except (TypeError, ValueError):
        raise ValueError("invalid song ids") from None
    with session("catalog", readonly=True) as cur:
        return slim_catalog.catalogue_rows(cur, ids)


def songs():
    return read(FILES[0])


def raw_songs():
    return read(FILES[1])
