"""Offline switch, whitelist and command-router snapshots for an isolated runtime."""
from contextlib import closing
from hashlib import file_digest, sha256
import json
import math
from pathlib import Path
import re
import sqlite3
from uuid import UUID

from psycopg2.extras import execute_values

from .control_routing import manifest_hash
from .control_switch import hashed
from .db import transaction
from .engine import fingerprint
from .relations import unique
from .runtime import run_id
from .shards import _version

KEY = 'control/dispatch'
_ROLES = {'pjsk', 'maimai', 'taiko'}
_SWITCH = {'feature_switch': ('group_id', 'feature', 'enabled', 'updated_at'),
           'handled_message': ('msg_id', 'created_at')}
_ROUTE = {'delivery': ('key', 'created'), 'recent_game': ('key', 'role', 'updated')}


def _snapshot(path, tables):
    path = Path(path).absolute()
    version = _version(path)
    with path.open('rb') as file:
        checksum = file_digest(file, 'sha256').hexdigest()
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro&immutable=1', uri=True)) as db:
        db.execute('PRAGMA trusted_schema=OFF')
        db.execute('PRAGMA query_only=ON')
        db.execute('BEGIN')
        if db.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
            raise ValueError('invalid routing backup')
        actual = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type IN ('table','view')")
                  if not r[0].startswith('sqlite_')}
        if actual != tables.keys():
            raise ValueError('unexpected control backup schema')
        for name, fields in tables.items():
            rows = db.execute(f'SELECT * FROM {name} ORDER BY rowid')
            if tuple(c[0] for c in rows.description) != fields:
                raise ValueError('unsupported control column layout')
            for index, row in enumerate(rows):
                yield _line(name, index, json.dumps(row, ensure_ascii=False, allow_nan=False).encode())
    if _version(path) != version:
        raise ValueError('unstable control snapshot')
    yield _line(next(iter(tables)) + '_file', 0, json.dumps(checksum).encode())


def _line(name, ordinal, raw):
    if not isinstance(raw, bytes):
        raise ValueError('explicit snapshot bytes required')
    return name, ordinal, sha256(raw).hexdigest(), raw


def _project(lines):
    flags, allowed, claims, recent, routes = {}, set(), [], [], []
    for name, _, checksum, raw in lines:
        if sha256(raw).hexdigest() != checksum:
            raise ValueError('control snapshot digest mismatch')
        value = json.loads(bytes(raw).decode('utf-8'), object_pairs_hook=unique)
        if name == 'feature_switch':
            group, feature, enabled, updated = value
            if (not isinstance(group, str) or not group.strip() or not isinstance(feature, str)
                    or not feature or enabled not in (0, 1) or type(updated) is not int):
                raise ValueError('malformed feature setting')
            group = group.strip()
            legacy = group.isdigit()
            if legacy:
                group = 'onebot_v11:' + group
            misplaced = bool(re.fullmatch('onebot_v11:[0-9A-F]{32}', group))
            if misplaced:
                group = 'qq_official:' + group.partition(':')[2]
            # Mirror legacy startup's two passes, including the equal-time tie.
            rank = updated, misplaced, legacy
            if (group, feature) not in flags or rank >= flags[group, feature][0]:
                flags[group, feature] = rank, bool(enabled)
        elif name == 'whitelist':
            for bot, groups in value.items():
                if not bot.strip() or not isinstance(groups, list):
                    raise ValueError('malformed whitelist')
                for group in groups:
                    if type(group) not in (str, int) or not str(group).strip():
                        raise ValueError('malformed allowed group')
                    allowed.add((bot.strip(), str(group).strip()))
        elif name == 'handled_message':
            key, created = value
            claims.append(('switch', hashed(key), float(created)))
        elif name == 'delivery':
            key, created = value
            claims.append(('routing', key, float(created)))
        elif name == 'recent_game':
            key, role, updated = value
            if role not in _ROLES:
                raise ValueError('invalid recent role')
            recent.append((key, role, float(updated)))
        elif name.startswith('manifest/'):
            role = name.split('/')[1]
            rows = value['rows']
            excluded = value['excluded_groups']
            if (role not in _ROLES or not isinstance(rows, list) or not isinstance(excluded, list)
                    or any(row['role'] != role or not row['id'] for row in rows)
                    or any(not re.fullmatch('[a-f0-9]{64}', key) for key in excluded)):
                raise ValueError('invalid command manifest')
            routes.append((role, manifest_hash(rows, excluded), rows, excluded))
        elif name not in ('feature_switch_file', 'delivery_file'):
            raise ValueError('unknown control input')
    for key, timestamp in ([(r[1], r[2]) for r in claims] + [(r[0], r[2]) for r in recent]):
        if not re.fullmatch('[a-f0-9]{64}', key) or not math.isfinite(timestamp):
            raise ValueError('invalid claim or recent game')
    return dict(feature_switch=[(*key, enabled, rank[0]) for key, (rank, enabled) in flags.items()],
                group_allow=list(allowed), message_claim=claims, recent_game=recent, route_manifest=routes)


def import_snapshot(engine, switch_path, whitelist_bytes, delivery_path=None, manifests=None):
    if engine.domain != 'control':
        raise ValueError('control engine required')
    try:
        lines = list(_snapshot(switch_path, _SWITCH))
        if delivery_path is not None:
            lines.extend(_snapshot(delivery_path, _ROUTE))
        lines.append(_line('whitelist', 0, whitelist_bytes))
        for role, raw in (manifests or {}).items():
            if role not in _ROLES:
                raise ValueError('invalid route role')
            lines.append(_line('manifest/'+role, 0, raw))
    except (OSError, ValueError, TypeError, sqlite3.Error):
        return engine.block(KEY, 'invalid_command_snapshot')
    issues = []
    try:
        _project(lines)
    except (AttributeError, ValueError, KeyError, TypeError, OverflowError, RecursionError):
        issues.append(('invalid_dispatch_payload', KEY))
    return engine.load(KEY, {'switch_input': lines}, issues)


def _write(cur, source, checksum, data):
    run = run_id()
    cur.execute("SELECT set_config('taiko.run_id',%s,true)", (run,))
    cur.execute("""INSERT INTO control.switch_source VALUES(%s,%s,%s,%s)
                   ON CONFLICT(run_id) DO NOTHING""", (run, source, KEY, checksum))
    if not cur.rowcount:
        cur.execute('SELECT source_run::text,partition_key,digest FROM control.switch_source WHERE run_id=%s', (run,))
        if cur.fetchone() != (source, KEY, checksum):
            raise ValueError('refusing to replace active switch settings')
        return False
    for name, rows in data.items():
        if name == 'route_manifest':
            execute_values(cur, 'INSERT INTO control.route_manifest(run_id,role,digest,rules,exclusions) VALUES %s',
                           ((run, role, version, json.dumps(body), excluded)
                            for role, version, body, excluded in rows))
            cur.execute('SELECT role,digest,rules,exclusions FROM control.route_manifest WHERE run_id=%s', (run,))
            actual = cur.fetchall()
        else:
            execute_values(cur, f'INSERT INTO control.{name} VALUES %s', ((run, *row) for row in rows))
            cur.execute(f'SELECT * FROM control.{name} WHERE run_id=%s', (run,))
            actual = [row[1:] for row in cur]
        if sorted(actual) != sorted(rows):
            raise ValueError('command snapshot projection mismatch')
    return True


def promote(conn, source_run):
    source = str(UUID(str(source_run)))
    if not run_id() or run_id() == source:
        raise ValueError('separate active control runtime required')
    with transaction(conn, 'control', 'loader') as cur:
        cur.execute("""SELECT 1 FROM control.migration_run m JOIN control.partition p USING(run_id)
                       WHERE run_id=%s AND source_system='runtime' AND partition_key='runtime'
                       AND status='verified' FOR SHARE OF p""", (run_id(),))
        if not cur.fetchone():
            raise ValueError('inactive control runtime')
        cur.execute("""SELECT expected_count,expected_hash FROM control.partition
                       WHERE run_id=%s AND partition_key=%s AND status='verified' FOR SHARE""", (source, KEY))
        expected = cur.fetchone()
        if not expected:
            raise ValueError('unverified command snapshot')
        cur.execute("""SELECT relation_name,ordinal,digest,original_bytes FROM control.switch_input
                       WHERE run_id=%s AND partition_key=%s ORDER BY relation_name,ordinal""", (source, KEY))
        lines = cur.fetchall()
        if fingerprint({'switch_input': lines}) != expected:
            raise ValueError('control partition changed')
        data = _project(lines)
        inserted = _write(cur, source, expected[1], data)
    return dict(resumed=not inserted, source_hash=expected[1], rows={k: len(v) for k, v in data.items()})
