"""Offline import and explicit promotion of a frozen, standalone MAKI ledger."""
from contextlib import closing
from hashlib import file_digest, sha256
import json
from pathlib import Path
import sqlite3
from uuid import UUID

from psycopg2.extras import execute_values

from .db import transaction
from .engine import fingerprint
from .growth import ledger
from .runtime import run_id
from .shards import _version

# Dependency order. Never use source-controlled names to construct SQL.
R2_TABLES = ('makina_goal_hint', 'makina_visit', 'makina_visit_event')
R2B_TABLES = ('makina_setting', 'equipped_item', 'personal_memory', 'practice_checklist', 'makina_review',
              'makina_send_intent')
R2C_TABLES = ('makina_progress',)
OPTIONAL_TABLES = (*R2_TABLES, *R2B_TABLES, *R2C_TABLES)
TABLES = (
    'player', 'profile', 'cycle', 'mission', 'evidence_event', 'crown_milestone', 'reward',
    'activity', 'inventory_entitlement', 'practice_preferences', 'plan_generation',
    'mission_replacement_history', 'achievement_unlock', 'purchase', 'equipped_title',
    'purchase_quote', 'growth_memory', 'legacy_profile', 'legacy_milestone',
    'continuous_adoption', 'practice_target', 'practice_observation', 'practice_event',
    'weekly_reward_budget', 'weekly_reward_opportunity', 'continuous_target_action',
    'practice_delivery_sync', 'practice_target_exposure', 'practice_evidence_gap',
    'practice_first_grant', 'practice_pending_goal', 'practice_sync_cursor',
    *OPTIONAL_TABLES,
)
KEY = 'makina/ledger'


def _line(name, ordinal, values):
    raw = json.dumps(values, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode()
    return name, ordinal, sha256(raw).hexdigest(), raw


def _backup(path):
    from taiko_bot.makina.schema import APPLICATION_ID, VERSION
    version = _version(path)
    with path.open('rb') as source:
        raw_hash = file_digest(source, 'sha256').hexdigest()
    lines, columns = [], {}
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro&immutable=1', uri=True)) as db:
        db.execute('PRAGMA trusted_schema=OFF')
        db.execute('PRAGMA query_only=ON')
        db.execute('BEGIN')
        if (db.execute('PRAGMA application_id').fetchone() != (APPLICATION_ID,)
                or db.execute('PRAGMA user_version').fetchone() != (VERSION,)):
            raise ValueError('unsupported growth snapshot version')
        if (db.execute('PRAGMA integrity_check').fetchall() != [('ok',)]
                or db.execute('PRAGMA foreign_key_check').fetchone()):
            raise ValueError('inconsistent growth ledger')
        objects = db.execute("SELECT name FROM sqlite_master WHERE type IN ('view','table')")
        names = {name for name, in objects if not name.startswith('sqlite_')}
        # Older v1 backups have no visit history. Do not fabricate any or
        # change the table set (and therefore the hash) of a frozen source.
        historical = ((), R2C_TABLES, (*R2B_TABLES, *R2C_TABLES), OPTIONAL_TABLES)
        if not any(names == set(TABLES).difference(missing) for missing in historical):
            raise ValueError('incomplete or unknown growth tables')
        mismatch = db.execute('''SELECT 1 FROM player p LEFT JOIN profile a USING(player)
                                 LEFT JOIN (SELECT player,sum(exp) exp,sum(sand) sand,sum(bond) bond
                                            FROM reward GROUP BY player) r USING(player)
                                 WHERE a.player IS NULL OR a.exp<>coalesce(r.exp,0)
                                    OR a.sand<>coalesce(r.sand,0) OR a.bond<>coalesce(r.bond,0)
                                 LIMIT 1''').fetchone()
        for table in TABLES:
            if table not in names:
                continue
            columns[table] = []
            for _, name, kind, _, _, _, hidden in db.execute(f'PRAGMA table_xinfo("{table}")'):
                if hidden or kind.upper() not in ('INTEGER', 'TEXT'):
                    raise ValueError('unsupported growth column')
                columns[table].append(name)
            for ordinal, *fields in db.execute(f'SELECT rowid,* FROM "{table}" ORDER BY rowid'):
                if any(value is not None and type(value) not in (int, str) for value in fields):
                    raise ValueError('unsupported growth value')
                lines.append(_line(table, ordinal, fields))
    if _version(path) != version:
        raise ValueError('unstable growth ledger snapshot')
    lines.append(_line('manifest', 0, dict(columns=columns, source_sha256=raw_hash)))
    return lines, [('reward_balance_mismatch', raw_hash)] if mismatch else []


def import_ledger(engine, path, *, expected_hash=None):
    if engine.domain != 'growth':
        raise ValueError('growth migration engine required')
    try:
        lines, issues = _backup(Path(path).absolute())
        if expected_hash and json.loads(lines[-1][-1])['source_sha256'] != expected_hash:
            raise ValueError('unexpected ledger hash')
    except (OSError, ValueError, sqlite3.Error):
        return engine.block(KEY, 'invalid_growth_snapshot')
    return engine.load(KEY, {'ledger_row': lines}, issues)


def _verified(cur, source):
    cur.execute("""SELECT expected_count,expected_hash FROM growth.partition
                   WHERE run_id=%s AND partition_key=%s AND status='verified'
                   AND difference_count=0 FOR SHARE""", (source, KEY))
    expected = cur.fetchone()
    if not expected:
        raise ValueError('unverified growth ledger')
    data = {name: [] for name in TABLES}
    manifest = {}

    def rows():
        with cur.connection.cursor(name='ledger_readback') as stream:
            stream.itersize = 256
            stream.execute("""SELECT relation_name,ordinal,digest,original_bytes FROM growth.ledger_row
                              WHERE run_id=%s AND partition_key=%s ORDER BY relation_name,ordinal""",
                           (source, KEY))
            for name, ordinal, checksum, raw in stream:
                if sha256(raw).hexdigest() != checksum:
                    raise ValueError('growth row digest mismatch')
                row = json.loads(bytes(raw))
                if name == 'manifest' and ordinal == 0:
                    manifest.update(row)
                else:
                    data[name].append(tuple(row))
                yield name, ordinal, checksum, raw
    if fingerprint({'ledger_row': rows()}) != expected:
        raise ValueError('growth partition changed after verification')
    for table in OPTIONAL_TABLES:
        if table not in manifest['columns'] and not data[table]:
            del data[table]
    return data, manifest


def _write(tx, source, data, manifest):
    cur = tx.cursor
    cur.execute('SELECT source_run::text,partition_key,rows,projected_hash FROM growth.ledger_source')
    previous = cur.fetchone()
    expected = fingerprint(data)
    if previous:
        if previous != (source, KEY, *expected):
            raise ValueError('a different ledger has been promoted')
        return expected, True

    for table in TABLES:
        cur.execute(f'SELECT * FROM growth.{table} LIMIT 1')
        if cur.fetchone():
            raise ValueError('cannot replace an existing growth ledger')
        if table not in data:
            continue
        if [c.name for c in cur.description] != [*manifest['columns'][table], 'run_id']:
            raise ValueError('growth ledger schema mismatch')
        execute_values(cur, f'INSERT INTO growth.{table} VALUES %s', data[table], page_size=128)

    def projected(table):
        with cur.connection.cursor(name='ledger_projection') as reader:
            reader.itersize = 256
            reader.execute(f'SELECT * FROM growth.{table}')
            for row in reader:
                yield row[:-1]

    actual = fingerprint({name: projected(name) for name in data})
    if actual != expected:
        raise ValueError('growth projection did not round-trip')
    cur.execute("""SELECT 1 FROM growth.player p LEFT JOIN growth.profile a USING(player)
                   LEFT JOIN (SELECT player,sum(exp) exp,sum(sand) sand,sum(bond) bond
                              FROM growth.reward GROUP BY player) r USING(player)
                   WHERE (a.exp,a.sand,a.bond) IS DISTINCT FROM
                         (coalesce(r.exp,0),coalesce(r.sand,0),coalesce(r.bond,0)) LIMIT 1""")
    if cur.fetchone():
        raise ValueError('growth profiles disagree with immutable rewards')
    cur.execute("""INSERT INTO growth.ledger_source(source_run,partition_key,rows,projected_hash)
                   VALUES(%s,%s,%s,%s)""", (source, KEY, *actual))
    return actual, False


def promote_ledger(conn, source_run, *, writer=None):
    source_run = str(UUID(str(source_run)))
    if not run_id() or source_run == run_id():
        raise ValueError('explicit separate growth runtime required')
    with transaction(conn, 'growth', 'loader') as reader:
        reader.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ')
        data, manifest = _verified(reader, source_run)
        with ledger(writer=writer) as tx:
            (count, digest), resumed = _write(tx, source_run, data, manifest)
    return dict(run_id=run_id(), source_run=source_run, source_sha256=manifest['source_sha256'],
                rows=count, projected_hash=digest, resumed=resumed)
