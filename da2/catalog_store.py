"""New DA2 catalog storage for the shared non-song datasets.

The six-table score/song model keeps its own schema.  This module owns the
replacement catalog namespace for data that used to live in catalog.dataset/
catalog.item and catalog.v2_chart.  Phase 2 moves the shared datasets here so
the active runtime no longer reads the retired JSON projection.
"""

import csv
import hashlib
import io
import json
import math

SCHEMA = "da2_catalog"
OWNER = "da2_catalog_owner"
APP_ROLES = (
    "da2_admin_app",
    "da2_catalog_app",
    "da2_catalog_loader",
    "da2_catalog_owner",
    "da2_score_app",
    "da2_score_owner",
)
WRITE_ROLES = ("da2_catalog_app", "da2_catalog_loader", "da2_catalog_owner")
MODEL = "ourtaiko-v2-62a3a597"
SHARED_NAMES = (
    "title_catalog_cache.json",
    "title_song_relations.json",
    "title_wikitable.json",
    "title_wikitable_cn.json",
    "cn_song_positions.json",
    "ourtaiko_charts.json",
    "song_id2tjapath.json",
    "taiko_song_database.json",
    "song_score.json",
    "taiko_goku_onis.json",
    "taiko_goku_all_levels_stream.json",
    "analyze_result_filtered.json",
    "branch_audio_manifest.json",
    "tja_note_counts.json",
    "music_donda_list.json",
    "song_difficulty.json",
    "region_map.json",
    "city.json",
    "arcade_map-v1",
    "grade_dojo_nijiiro_2025_simple.json",
    "grade_dojo_nijiiro_2026_simple.json",
    "grade_dojo_nijiiro_history_simple.json",
    "progress-options-v1",
    "catalog_constants.json",
    "twso_data.json",
    "twso_cn_data.json",
    "_index.json",
    "README.md",
    "song_alias.json",
)
CONSTANT_HEADER = (
    "id", "title", "difficulty", "totalNotes", "sub_constant_1", "main_constant",
    "sub_constant_2", "stamina", "handspeed", "burst", "complex", "rhythm",
)


def _check_roles(cur):
    cur.execute("SELECT rolname FROM pg_roles WHERE rolname=ANY(%s)", ([OWNER, *APP_ROLES],))
    present = {row[0] for row in cur}
    if set(APP_ROLES) - present:
        raise ValueError("missing DA2 catalog roles: " + ", ".join(sorted(set(APP_ROLES) - present)))


def install(conn):
    """Install the new shared-catalog namespace and its typed datasets."""
    with conn, conn.cursor() as cur:
        _check_roles(cur)
        cur.execute(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA} AUTHORIZATION {OWNER}")
        cur.execute(f"SET LOCAL ROLE {OWNER}")
        cur.execute(
            f"""CREATE TABLE IF NOT EXISTS {SCHEMA}.chart_constant (
                chart_id bigint PRIMARY KEY,
                sub_constant_1 numeric,
                main_constant numeric,
                sub_constant_2 numeric,
                stamina numeric,
                handspeed numeric,
                burst numeric,
                complex numeric,
                rhythm numeric
            )"""
        )
        cur.execute(
            f"""CREATE TABLE IF NOT EXISTS {SCHEMA}.rating_const (
                const_key text PRIMARY KEY,
                score numeric NOT NULL
            )"""
        )
        cur.execute(
            f"""CREATE TABLE IF NOT EXISTS {SCHEMA}.rating_song (
                song_id bigint NOT NULL,
                level smallint NOT NULL CHECK (level BETWEEN 1 AND 5),
                ordinal integer NOT NULL,
                external_key text NOT NULL,
                title_cn text,
                title text,
                bpm text,
                url text,
                combo integer,
                score numeric,
                roll_time text,
                balloon_num integer,
                stamina numeric,
                average numeric,
                hs_change numeric,
                bpm_change numeric,
                division numeric,
                complex_proc numeric,
                avg_density numeric,
                instant_density numeric,
                rhythm numeric,
                high_speed numeric,
                complex_egg numeric,
                PRIMARY KEY (song_id, level),
                UNIQUE (ordinal),
                UNIQUE (external_key)
            )"""
        )
        cur.execute(
            f"""CREATE OR REPLACE VIEW {SCHEMA}.rating_item AS
                SELECT 0::bigint AS ordinal,
                       NULL::text AS external_key,
                       NULL::bigint AS song_id,
                       NULL::smallint AS level,
                       jsonb_build_object(
                         'const_table',
                         jsonb_build_object(
                           'const_to_score',
                           COALESCE((SELECT jsonb_object_agg(const_key, score)
                                       FROM {SCHEMA}.rating_const), '{{}}'::jsonb)
                         )
                       ) AS attributes
                UNION ALL
                SELECT ordinal, external_key, song_id, level,
                       jsonb_build_object(
                         'id', song_id,
                         'level', level,
                         'combo', combo,
                         'score', score,
                         'bpm', bpm,
                         'url', url,
                         '曲名', title,
                         'song_name_cn', title_cn,
                         'roll_time', roll_time,
                         'balloon_num', COALESCE(to_jsonb(balloon_num), '"-"'::jsonb),
                         '体力', stamina,
                         '平均', average,
                         'HS变化', hs_change,
                         'BPM变化', bpm_change,
                         '叩き分け', division,
                         '复合处理', complex_proc,
                         '平均密度', avg_density,
                         '瞬间密度', instant_density,
                         '节奏处理', rhythm,
                         '高速处理', high_speed,
                         '复杂鱼蛋处理', complex_egg
                       )
                  FROM {SCHEMA}.rating_song
                UNION ALL
                SELECT NULL::bigint, NULL::text, NULL::bigint, NULL::smallint, NULL::jsonb
                 WHERE false
                ORDER BY ordinal"""
        )
        cur.execute(
            f"""CREATE OR REPLACE VIEW {SCHEMA}.rating_document AS
                SELECT jsonb_build_object(
                         'const_table',
                         jsonb_build_object(
                           'const_to_score',
                           COALESCE((SELECT jsonb_object_agg(const_key, score)
                                       FROM {SCHEMA}.rating_const), '{{}}'::jsonb)
                         ),
                         'songs',
                         COALESCE((SELECT jsonb_object_agg(external_key, attributes)
                                     FROM {SCHEMA}.rating_item WHERE ordinal > 0), '{{}}'::jsonb)
                       ) AS document"""
        )
        cur.execute(
            f"""CREATE TABLE IF NOT EXISTS {SCHEMA}.random_v2 (
                run_id uuid PRIMARY KEY,
                manifest bytea NOT NULL,
                summary bytea NOT NULL,
                skipped bytea NOT NULL,
                constants_digest text NOT NULL,
                paths_digest text NOT NULL,
                created_at timestamp with time zone NOT NULL DEFAULT now()
            )"""
        )
        cur.execute(
            f"""CREATE TABLE IF NOT EXISTS {SCHEMA}.random_v2_increment (
                run_id uuid NOT NULL REFERENCES {SCHEMA}.random_v2(run_id) ON DELETE CASCADE,
                model text NOT NULL,
                song_id bigint NOT NULL CHECK (song_id > 0),
                difficulty text NOT NULL CHECK (difficulty IN ('hard','oni','edit')),
                result jsonb NOT NULL CHECK (jsonb_typeof(result)='object'),
                created_at timestamp with time zone NOT NULL DEFAULT now(),
                PRIMARY KEY (run_id,model,song_id,difficulty)
            )"""
        )
        cur.execute(
            f"""CREATE TABLE IF NOT EXISTS {SCHEMA}.ourtaiko_input (
                run_id uuid NOT NULL,
                digest text NOT NULL CHECK (length(digest)=64),
                charts jsonb NOT NULL CHECK (jsonb_array_length(charts) BETWEEN 1 AND 50000),
                fetched_at timestamp with time zone NOT NULL DEFAULT now(),
                PRIMARY KEY (run_id,digest)
            )"""
        )
        cur.execute(
            f"""CREATE TABLE IF NOT EXISTS {SCHEMA}.shared_dataset (
                name text PRIMARY KEY,
                digest text NOT NULL,
                byte_size bigint NOT NULL,
                row_count integer NOT NULL,
                original_bytes bytea NOT NULL,
                updated_at timestamp with time zone NOT NULL DEFAULT now()
            )"""
        )
        cur.execute(
            f"""CREATE TABLE IF NOT EXISTS {SCHEMA}.shared_item (
                name text NOT NULL REFERENCES {SCHEMA}.shared_dataset(name) ON DELETE CASCADE,
                ordinal integer NOT NULL,
                external_key text,
                song_id text,
                level text,
                attributes jsonb NOT NULL,
                PRIMARY KEY (name,ordinal)
            )"""
        )
        cur.execute(
            f"""CREATE TABLE IF NOT EXISTS {SCHEMA}.alias_action (
                id bigserial PRIMARY KEY,
                at timestamp with time zone NOT NULL DEFAULT now(),
                action text NOT NULL,
                user_id text,
                user_nickname text,
                group_id text,
                group_name text,
                song_id text,
                song_title text,
                alias text
            )"""
        )
        cur.execute("RESET ROLE")
        cur.execute(f"GRANT USAGE ON SCHEMA {SCHEMA} TO " + ", ".join(APP_ROLES))
        for name in ("chart_constant", "rating_const", "rating_song", "rating_item", "rating_document",
                     "random_v2", "random_v2_increment", "ourtaiko_input",
                     "shared_dataset", "shared_item", "alias_action"):
            cur.execute(f"GRANT SELECT ON {SCHEMA}.{name} TO " + ", ".join(APP_ROLES))
        for name in ("chart_constant", "rating_const", "rating_song", "random_v2_increment",
                     "ourtaiko_input", "shared_dataset", "shared_item", "alias_action"):
            cur.execute(
                f"GRANT SELECT, INSERT, UPDATE, DELETE ON {SCHEMA}.{name} TO " + ", ".join(WRITE_ROLES)
            )
        cur.execute(
            f"GRANT SELECT, INSERT, UPDATE, DELETE ON {SCHEMA}.shared_dataset, {SCHEMA}.shared_item TO da2_admin_app"
        )
        cur.execute(
            f"GRANT USAGE, SELECT ON SEQUENCE {SCHEMA}.alias_action_id_seq TO " + ", ".join(WRITE_ROLES)
        )
    return True


def migrate_chart_constants(conn, run_id):
    """Backfill chart_constant from the old V2 projection for one release."""
    with conn, conn.cursor() as cur:
        cur.execute(
            f"""INSERT INTO {SCHEMA}.chart_constant
                (chart_id, sub_constant_1, main_constant, sub_constant_2,
                 stamina, handspeed, burst, complex, rhythm)
                SELECT c.id, v.sub_constant_1, v.main_constant, v.sub_constant_2,
                       v.stamina, v.handspeed, v.burst, v.complex, v.rhythm
                  FROM da2_slim.chart c
                  JOIN catalog.v2_chart v
                    ON v.run_id=%s AND v.song_id=c.song_id
                   AND v.difficulty=CASE c.course
                       WHEN 3 THEN 'hard' WHEN 4 THEN 'oni' WHEN 5 THEN 'edit' END
                 WHERE c.side='single' AND c.course IN (3,4,5)
                   AND c.rating_constant IS NOT NULL
                ON CONFLICT (chart_id) DO UPDATE SET
                    sub_constant_1=EXCLUDED.sub_constant_1,
                    main_constant=EXCLUDED.main_constant,
                    sub_constant_2=EXCLUDED.sub_constant_2,
                    stamina=EXCLUDED.stamina,
                    handspeed=EXCLUDED.handspeed,
                    burst=EXCLUDED.burst,
                    complex=EXCLUDED.complex,
                    rhythm=EXCLUDED.rhythm""",
            (run_id,),
        )
        migrated = cur.rowcount
        cur.execute(
            f"""SELECT count(*) FROM da2_slim.chart c
                 JOIN {SCHEMA}.chart_constant k ON k.chart_id=c.id
                WHERE c.side='single' AND c.course IN (3,4,5)
                  AND c.rating_constant IS NOT NULL"""
        )
        total = cur.fetchone()[0]
    return {"migrated": migrated, "total": total}


def write_chart_constants(cursor, song_ids, constants):
    """Replace the V2 constants for the charts of one catalog publication."""
    if not song_ids or constants is None:
        return
    cursor.execute(
        """SELECT id,song_id,course FROM da2_slim.chart
           WHERE side='single' AND song_id=ANY(%s)""",
        (list(song_ids),),
    )
    chart_ids = {(sid, course): chart_id for chart_id, sid, course in cursor}
    desired = {}
    for (sid, course), values in constants.items():
        chart_id = chart_ids.get((sid, course))
        if chart_id is None:
            continue
        desired[chart_id] = (
            chart_id,
            values.get("sub_constant_1"),
            values.get("main_constant"),
            values.get("sub_constant_2"),
            values.get("stamina"),
            values.get("handspeed"),
            values.get("burst"),
            values.get("complex"),
            values.get("rhythm"),
        )
    if desired:
        cursor.executemany(
            f"""INSERT INTO {SCHEMA}.chart_constant
               (chart_id, sub_constant_1, main_constant, sub_constant_2,
                stamina, handspeed, burst, complex, rhythm)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
               ON CONFLICT (chart_id) DO UPDATE SET
                 sub_constant_1=EXCLUDED.sub_constant_1,
                 main_constant=EXCLUDED.main_constant,
                 sub_constant_2=EXCLUDED.sub_constant_2,
                 stamina=EXCLUDED.stamina,
                 handspeed=EXCLUDED.handspeed,
                 burst=EXCLUDED.burst,
                 complex=EXCLUDED.complex,
                 rhythm=EXCLUDED.rhythm""",
            list(desired.values()),
        )
    cursor.execute(
        f"""SELECT k.chart_id
             FROM {SCHEMA}.chart_constant k
             JOIN da2_slim.chart c ON c.id=k.chart_id
            WHERE c.song_id=ANY(%s) AND c.side='single'""",
        (list(song_ids),),
    )
    stale = [row[0] for row in cursor if row[0] not in desired]
    if stale:
        cursor.execute(f"DELETE FROM {SCHEMA}.chart_constant WHERE chart_id=ANY(%s)", (stale,))


def _number(value):
    if value is None or value == "" or value == "-":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _integer(value):
    if value is None or value == "" or value == "-":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        try:
            return int(float(value))
        except (TypeError, ValueError):
            return None


def _text(value):
    return None if value is None else str(value)


def write_rating(cursor, document):
    """Replace the V1 rating snapshot from the old document shape."""
    if isinstance(document, str):
        document = json.loads(document)
    if not isinstance(document, dict):
        raise ValueError("invalid rating document")
    songs = document.get("songs")
    const_table = document.get("const_table") or {}
    if not isinstance(songs, dict) or not isinstance(const_table, dict):
        raise ValueError("invalid rating document")
    const_to_score = const_table.get("const_to_score") or {}
    const_rows = [(str(key), float(value)) for key, value in const_to_score.items()]
    song_rows = []
    for ordinal, (external_key, row) in enumerate(songs.items(), 1):
        if not isinstance(row, dict):
            continue
        song_id = _integer(row.get("id"))
        level = _integer(row.get("level"))
        if not song_id or not level:
            continue
        balloon = row.get("balloon_num")
        if isinstance(balloon, (int, float)):
            balloon = int(balloon)
        else:
            balloon = _integer(balloon)
        song_rows.append((
            song_id, level, ordinal, str(external_key),
            _text(row.get("song_name_cn")), _text(row.get("曲名")),
            _text(row.get("bpm")), _text(row.get("url")),
            _integer(row.get("combo")), _number(row.get("score")),
            _text(row.get("roll_time")), balloon,
            _number(row.get("体力")), _number(row.get("平均")),
            _number(row.get("HS变化")), _number(row.get("BPM变化")),
            _number(row.get("叩き分け")), _number(row.get("复合处理")),
            _number(row.get("平均密度")), _number(row.get("瞬间密度")),
            _number(row.get("节奏处理")), _number(row.get("高速处理")),
            _number(row.get("复杂鱼蛋处理")),
        ))
    cursor.execute(f"DELETE FROM {SCHEMA}.rating_song")
    cursor.execute(f"DELETE FROM {SCHEMA}.rating_const")
    if const_rows:
        cursor.executemany(
            f"INSERT INTO {SCHEMA}.rating_const(const_key,score) VALUES (%s,%s)", const_rows
        )
    if song_rows:
        cursor.executemany(
            f"""INSERT INTO {SCHEMA}.rating_song
                (song_id,level,ordinal,external_key,title_cn,title,bpm,url,combo,score,
                 roll_time,balloon_num,stamina,average,hs_change,bpm_change,division,
                 complex_proc,avg_density,instant_density,rhythm,high_speed,complex_egg)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,
                        %s,%s,%s)""",
            song_rows,
        )
    return {"const": len(const_rows), "songs": len(song_rows)}


def migrate_rating(conn, run_id):
    with conn, conn.cursor() as cur:
        cur.execute(
            "SELECT convert_from(original_bytes,'UTF8') FROM catalog.dataset "
            "WHERE run_id=%s AND name='rating_structured_with_ids.json'",
            (run_id,),
        )
        row = cur.fetchone()
        if not row:
            raise ValueError("rating dataset missing")
        document = json.loads(row[0])
        result = write_rating(cur, document)
    return result


def migrate_random_state(conn, run_id):
    """Copy the pinned simulation and OurTaiko staging rows for one release."""
    with conn, conn.cursor() as cur:
        cur.execute(
            f"""INSERT INTO {SCHEMA}.random_v2
                (run_id,manifest,summary,skipped,constants_digest,paths_digest)
                SELECT run_id,manifest,summary,skipped,constants_digest,paths_digest
                  FROM catalog.random_v2 WHERE run_id=%s
                ON CONFLICT (run_id) DO UPDATE SET
                  manifest=EXCLUDED.manifest,summary=EXCLUDED.summary,skipped=EXCLUDED.skipped,
                  constants_digest=EXCLUDED.constants_digest,paths_digest=EXCLUDED.paths_digest""",
            (run_id,),
        )
        cur.execute(
            f"""INSERT INTO {SCHEMA}.random_v2_increment
                (run_id,model,song_id,difficulty,result,created_at)
                SELECT run_id,model,song_id,difficulty,result,created_at
                  FROM catalog.random_v2_increment WHERE run_id=%s
                ON CONFLICT (run_id,model,song_id,difficulty) DO UPDATE SET
                  result=EXCLUDED.result,created_at=EXCLUDED.created_at""",
            (run_id,),
        )
        increments = cur.rowcount
        cur.execute(
            f"""INSERT INTO {SCHEMA}.ourtaiko_input(run_id,digest,charts,fetched_at)
                SELECT run_id,digest,charts,fetched_at FROM catalog.ourtaiko_input
                 WHERE run_id=%s
                ON CONFLICT (run_id,digest) DO NOTHING""",
            (run_id,),
        )
        inputs = cur.rowcount
        cur.execute(f"SELECT count(*) FROM {SCHEMA}.ourtaiko_input WHERE run_id=%s", (run_id,))
        total_inputs = cur.fetchone()[0]
    return {"increments": increments, "ourtaiko_inputs": inputs, "ourtaiko_total": total_inputs}


def save_random_chart(cursor, run_id, item):
    """Validate and store one pinned simulation result in the new catalog."""
    if not isinstance(item, dict):
        raise ValueError("invalid simulation row")
    song_id = int(item.get("songId"))
    difficulty = item.get("difficulty")
    if difficulty not in ("hard", "oni", "edit"):
        raise ValueError("invalid simulation difficulty")
    cursor.execute(
        f"""SELECT c.notes,k.sub_constant_1,k.main_constant,k.sub_constant_2,
                   k.stamina,k.handspeed,k.burst,k.complex,k.rhythm
              FROM da2_slim.chart c
              JOIN {SCHEMA}.chart_constant k ON k.chart_id=c.id
             WHERE c.song_id=%s AND c.side='single'
               AND c.course=CASE %s WHEN 'hard' THEN 3 WHEN 'oni' THEN 4 WHEN 'edit' THEN 5 END""",
        (song_id, difficulty),
    )
    row = cursor.fetchone()
    if row is None:
        raise ValueError("simulation chart missing")
    notes, *constants = row
    if (item.get("side") != "single" or item.get("branch") not in ("master", "unbranched")
            or item.get("course") not in (difficulty, difficulty + "_single")
            or int(item.get("totalNotes", -1)) != notes):
        raise ValueError("simulation chart mismatch")
    original = item.get("original")
    if not isinstance(original, dict):
        raise ValueError("simulation originals missing")
    fields = ("subConstant1", "mainConstant", "subConstant2", "stamina",
              "handspeed", "burst", "complex", "rhythm")
    for key, value in zip(fields, constants):
        actual = original.get(key)
        if actual is None or value is None or abs(float(actual) - float(value)) > 1e-9 * max(
                1.0, abs(float(actual)), abs(float(value))):
            raise ValueError("simulation originals mismatch")
    for mode in ("small", "large"):
        mode_row = item.get(mode)
        if not isinstance(mode_row, dict):
            raise ValueError("simulation mode missing")
        for field in fields:
            mean = (mode_row.get(field) or {}).get("mean")
            if (not isinstance(mean, (int, float)) or isinstance(mean, bool)
                    or not math.isfinite(float(mean))):
                raise ValueError("simulation mean invalid")
    cursor.execute(
        f"""INSERT INTO {SCHEMA}.random_v2_increment AS prior
              (run_id,model,song_id,difficulty,result,created_at)
            VALUES (%s,%s,%s,%s,%s::jsonb,clock_timestamp())
            ON CONFLICT (run_id,model,song_id,difficulty) DO UPDATE SET
              result=EXCLUDED.result,created_at=clock_timestamp()
            WHERE prior.result->>'totalNotes' IS DISTINCT FROM EXCLUDED.result->>'totalNotes'""",
        (run_id, MODEL, song_id, difficulty,
         json.dumps(item, ensure_ascii=False, allow_nan=False)),
    )
    return cursor.rowcount > 0


def _copy_shared(cursor, run_id, names):
    copied = 0
    for name in names:
        if name not in SHARED_NAMES:
            raise ValueError(f"unknown shared catalog dataset: {name}")
        cursor.execute(
            "SELECT name FROM catalog.dataset WHERE run_id=%s AND name=%s", (run_id, name)
        )
        if cursor.fetchone() is None:
            continue
        cursor.execute(
            f"""INSERT INTO {SCHEMA}.shared_dataset
                (name,digest,byte_size,row_count,original_bytes,updated_at)
                SELECT name,digest,byte_size,row_count,original_bytes,now()
                  FROM catalog.dataset WHERE run_id=%s AND name=%s
                ON CONFLICT (name) DO UPDATE SET
                  digest=EXCLUDED.digest,byte_size=EXCLUDED.byte_size,
                  row_count=EXCLUDED.row_count,original_bytes=EXCLUDED.original_bytes,
                  updated_at=now()""",
            (run_id, name),
        )
        cursor.execute(f"DELETE FROM {SCHEMA}.shared_item WHERE name=%s", (name,))
        cursor.execute(
            f"""INSERT INTO {SCHEMA}.shared_item
                (name,ordinal,external_key,song_id,level,attributes)
                SELECT name,ordinal,external_key,song_id,level,attributes
                  FROM catalog.item WHERE run_id=%s AND name=%s ORDER BY ordinal""",
            (run_id, name),
        )
        copied += 1
    return copied


def read_shared_value(cursor, name):
    cursor.execute(f"SELECT original_bytes FROM {SCHEMA}.shared_dataset WHERE name=%s", (name,))
    row = cursor.fetchone()
    if row is None:
        raise ValueError(f"missing shared catalog dataset: {name}")
    return json.loads(bytes(row[0]).decode("utf-8-sig"))


SHARED_MULTI = {
    "song_alias.json",
    "song_score.json",
    "taiko_goku_onis.json",
    "taiko_goku_all_levels_stream.json",
}


def write_shared_documents(cursor, documents):
    """Write shared documents directly into the new catalog (no legacy reads)."""
    written = []
    for name, document in documents.items():
        if name not in SHARED_NAMES:
            raise ValueError(f"unknown shared catalog dataset: {name}")
        body = json.dumps(document, ensure_ascii=False, allow_nan=False,
                          separators=(",", ":")).encode("utf-8")
        if name not in SHARED_MULTI:
            items = [(0, None, None, document)]
        else:
            if not isinstance(document, list):
                raise ValueError(f"shared catalog dataset is not an array: {name}")
            items = []
            for ordinal, row in enumerate(document):
                if not isinstance(row, dict):
                    raise ValueError(f"invalid row in shared catalog dataset: {name}")
                items.append((ordinal,
                              None if row.get("id") is None else str(row.get("id")),
                              None if row.get("level") is None else str(row.get("level")),
                              row))
        cursor.execute(
            f"""INSERT INTO {SCHEMA}.shared_dataset
                (name,digest,byte_size,row_count,original_bytes,updated_at)
                VALUES (%s,%s,%s,%s,%s,now())
                ON CONFLICT (name) DO UPDATE SET
                  digest=EXCLUDED.digest,byte_size=EXCLUDED.byte_size,row_count=EXCLUDED.row_count,
                  original_bytes=EXCLUDED.original_bytes,updated_at=now()""",
            (name, hashlib.sha256(body).hexdigest(), len(body), len(items), body),
        )
        cursor.execute(f"DELETE FROM {SCHEMA}.shared_item WHERE name=%s", (name,))
        for ordinal, song_id, level, row in items:
            cursor.execute(
                f"""INSERT INTO {SCHEMA}.shared_item
                    (name,ordinal,external_key,song_id,level,attributes)
                    VALUES (%s,%s,NULL,%s,%s,%s::jsonb)""",
                (name, ordinal, song_id, level,
                 json.dumps(row, ensure_ascii=False, allow_nan=False)),
            )
        written.append(name)
    return len(written)


def write_song_alias(cursor, rows):
    if not isinstance(rows, list):
        raise ValueError("song_alias must be an array")
    body = json.dumps(rows, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
    digest = hashlib.sha256(body).hexdigest()
    cursor.execute(
        f"""INSERT INTO {SCHEMA}.shared_dataset
            (name,digest,byte_size,row_count,original_bytes,updated_at)
            VALUES ('song_alias.json',%s,%s,%s,%s,now())
            ON CONFLICT (name) DO UPDATE SET
              digest=EXCLUDED.digest,byte_size=EXCLUDED.byte_size,row_count=EXCLUDED.row_count,
              original_bytes=EXCLUDED.original_bytes,updated_at=now()""",
        (digest, len(body), len(rows), body),
    )
    cursor.execute(f"DELETE FROM {SCHEMA}.shared_item WHERE name='song_alias.json'")
    for ordinal, row in enumerate(rows):
        if not isinstance(row, dict):
            raise ValueError("invalid song_alias row")
        cursor.execute(
            f"""INSERT INTO {SCHEMA}.shared_item
                (name,ordinal,external_key,song_id,level,attributes)
                VALUES ('song_alias.json',%s,NULL,%s,%s,%s::jsonb)""",
            (ordinal, None if row.get("id") is None else str(row.get("id")),
             None if row.get("level") is None else str(row.get("level")),
             json.dumps(row, ensure_ascii=False, allow_nan=False)),
        )
    return len(rows)


def append_alias_action(cursor, record):
    cursor.execute(
        f"""INSERT INTO {SCHEMA}.alias_action
            (action,user_id,user_nickname,group_id,group_name,song_id,song_title,alias)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",
        (str(record.get("action") or "add_alias"), record.get("user_id"), record.get("user_nickname"),
         record.get("group_id"), record.get("group_name"), record.get("song_id"),
         record.get("song_title"), record.get("alias")),
    )


def migrate_shared(conn, run_id, names=None):
    with conn, conn.cursor() as cur:
        return {"datasets": _copy_shared(cur, run_id, SHARED_NAMES if names is None else names)}


def copy_shared_from_legacy(cursor, run_id, names):
    return _copy_shared(cursor, run_id, names)


def read_shared_documents(cursor, names):
    result = {}
    for name in names:
        if name not in SHARED_NAMES:
            raise ValueError(f"unknown shared catalog dataset: {name}")
        cursor.execute(
            f"SELECT original_bytes FROM {SCHEMA}.shared_dataset WHERE name=%s", (name,)
        )
        row = cursor.fetchone()
        if row is None:
            raise ValueError(f"missing shared catalog dataset: {name}")
        result[name] = json.loads(bytes(row[0]).decode("utf-8-sig"))
    return result


def rating_document(cursor):
    cursor.execute(f"SELECT document FROM {SCHEMA}.rating_document")
    row = cursor.fetchone()
    if not row:
        raise ValueError("rating document is not installed")
    return row[0]


def constants_csv(cursor):
    cursor.execute(
        f"""SELECT c.song_id,s.title,
                   CASE c.course WHEN 3 THEN 'hard' WHEN 4 THEN 'oni' WHEN 5 THEN 'edit' END,
                   c.notes,k.sub_constant_1,k.main_constant,k.sub_constant_2,
                   k.stamina,k.handspeed,k.burst,k.complex,k.rhythm
              FROM da2_slim.chart c
              JOIN da2_slim.song s ON s.id=c.song_id
              JOIN {SCHEMA}.chart_constant k ON k.chart_id=c.id
             WHERE c.side='single' AND c.course IN (3,4,5) AND c.rating_constant IS NOT NULL
             ORDER BY c.song_id,c.course"""
    )
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(CONSTANT_HEADER)
    for row in cursor:
        writer.writerow(["" if value is None else value for value in row])
    return stream.getvalue()
