"""Explicit verified shard promotion to a *different* isolated business run.

The migration role checks the original typed partition and its exact text.
The application role writes one empty namespace under its business writer lock.
There is no file access, identifier translation or implicit run selection here.
"""
from hashlib import sha256
import json
from uuid import UUID

from psycopg2.extras import execute_values, register_default_jsonb

from .db import transaction
from .engine import fingerprint
from .growth import _lock
from .runtime import run_id, session
from .shards import COLUMNS, _frame, _validate_portfolio, _validate_practice

_DOMAINS = {'practice': 'score', 'portfolio': 'portfolio'}
_DOCUMENTS = {'material', 'state', 'baseline', 'actions', 'growth', 'result', 'body'}
_ORDERED = {'batches', 'events'}


def _read_partition(cur, family, run, scope, key):
    domain = _DOMAINS[family]
    prefix = run, key
    cur.execute(f"""
        SELECT source_hash, logical_hash, table_count, expected_count, expected_hash
        FROM {domain}.shard s JOIN {domain}.partition p USING(run_id,partition_key)
        WHERE run_id=%s AND partition_key=%s AND scope_key=%s AND status='verified'
          AND expected_count=imported_count AND expected_hash=actual_hash AND difference_count=0
        FOR SHARE OF p""", (*prefix, scope))
    source = cur.fetchone()
    if source is None:
        raise ValueError('shard has not passed migration verification')
    raw_hash, logical, table_count, count, checksum = source
    cur.execute(f'SELECT name,row_count FROM {domain}.shard_table '
                'WHERE run_id=%s AND partition_key=%s AND scope_key=%s', (*prefix, scope))
    counts = dict(cur)
    if len(counts) != table_count or not counts.keys() <= COLUMNS[family].keys():
        raise ValueError('incomplete shard inventory')

    def rows(table):
        with cur.connection.cursor(name='verify_shard') as reader:
            reader.itersize = 16 if table == 'export_line' else 2048
            reader.execute(f'SELECT * FROM {domain}.{table} WHERE run_id=%s AND partition_key=%s', prefix)
            for row in reader:
                yield row[2:]

    relations = ['shard', 'shard_table', 'export_line', 'document_node']
    relations.extend(('evidence_' if family == 'practice' else '') + name for name in counts)
    if fingerprint({name: rows(name) for name in relations}) != (count, checksum):
        raise ValueError('partition changed after verification')

    tables = {}
    digest = sha256()
    _frame(digest, ('shard-v1', family, scope))
    for table, columns in COLUMNS[family].items():
        if table not in counts:
            continue
        _frame(digest, (table, *columns))
        result = tables[table] = []
        with cur.connection.cursor(name='read_lines') as stream:
            stream.itersize = 16
            stream.execute(f'SELECT ordinal,digest,original_bytes FROM {domain}.export_line '
                           'WHERE run_id=%s AND partition_key=%s AND relation_name=%s ORDER BY ordinal',
                           (*prefix, table))
            for ordinal, expected, raw in stream:
                record = json.loads(bytes(raw))
                if (sha256(raw).hexdigest() != expected or len(record) != len(columns)+1
                        or record[0] != ordinal):
                    raise ValueError('invalid row export')
                _frame(digest, record)
                result.append((scope, *record))
        if counts[table] != len(result):
            raise ValueError('missing original rows')
    if digest.hexdigest() != logical:
        raise ValueError('logical shard digest changed')
    if family == 'practice':
        _validate_practice(tables)
    else:
        _validate_portfolio(tables)
    return raw_hash, logical, tables


def _projection(family, table, rows):
    # SQLite rowids select the latest batch and event order. Preserve relative
    # order for those two tables, including when the source rowids have gaps.
    columns = COLUMNS[family][table]
    for index, row in enumerate(rows):
        values = []
        for name, value in zip(columns, row, strict=True):
            if family == 'portfolio' and name in _DOCUMENTS and value is not None:
                # JSONB reorders object keys. The exact original text remains
                # covered by the source digest and the immutable export lines.
                value = json.dumps(json.loads(value), sort_keys=True, allow_nan=False, ensure_ascii=False)
            values.append(value)
        yield (index, *values) if table in _ORDERED else tuple(values)


def _write(cur, domain, family, scope, source_run, key, logical, tables):
    cur.execute("SELECT set_config('taiko.scope_key', %s, true)", (scope,))
    if domain == 'score':
        cur.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))', (f'score/{run_id()}/{scope}',))
    else:
        _lock(cur, domain, scope)
    register_default_jsonb(cur, loads=lambda raw: raw)
    cur.execute(f'SELECT source_run::text,partition_key,logical_hash,rows,projected_hash '
                f'FROM {domain}.live_shard_source WHERE scope_key=%s', (scope,))
    receipt = cur.fetchone()
    expected = fingerprint({
        name: _projection(family, name, (row[2:] for row in tables.get(name, ())))
        for name in COLUMNS[family]
    })
    if receipt is not None:
        if receipt != (source_run, key, logical, *expected):
            raise ValueError('namespace already promoted from another source')
        return expected, True
    for name, columns in COLUMNS[family].items():
        cur.execute(f'SELECT 1 FROM {domain}.live_{name} LIMIT 1')
        if cur.fetchone():
            raise ValueError('refusing to overwrite existing business data')
        execute_values(cur, f"INSERT INTO {domain}.live_{name}({','.join(columns)}) VALUES %s",
                       (row[2:] for row in tables.get(name, ())), page_size=16)

    def projected(name):
        columns = ','.join(COLUMNS[family][name])
        order = ' ORDER BY rowid' if name in _ORDERED else ''
        with cur.connection.cursor(name='read_projection') as reader:
            reader.itersize = 16
            register_default_jsonb(reader, loads=lambda raw: raw)
            reader.execute(f'SELECT {columns} FROM {domain}.live_{name}{order}')
            yield from _projection(family, name, reader)

    actual = fingerprint({name: projected(name) for name in COLUMNS[family]})
    if actual != expected:
        raise ValueError('shard projection differs from the source')
    cur.execute(f'INSERT INTO {domain}.live_shard_source '
                '(scope_key,source_run,partition_key,logical_hash,rows,projected_hash) '
                'VALUES (%s,%s,%s,%s,%s,%s)', (scope, source_run, key, logical, *actual))
    return actual, False


def promote(conn, family, source_run, scope_key, *, writer=None):
    """Resume without replacing any changes made after the original promotion."""
    domain = _DOMAINS[family]
    source_run = str(UUID(str(source_run)))
    if not scope_key or not run_id() or run_id() == source_run:
        raise ValueError('explicit source namespace and distinct business run required')
    key = family + '/' + sha256(scope_key.encode()).hexdigest()
    with transaction(conn, domain, 'loader') as reader:
        reader.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ')
        raw, logical, tables = _read_partition(reader, family, source_run, scope_key, key)
        with (writer or session)(domain) as cursor:
            (count, digest), resumed = _write(cursor, domain, family, scope_key, source_run, key, logical, tables)
    return dict(partition_key=key, source_run=source_run, run_id=run_id(), rows=count, source_sha256=raw,
                logical_hash=logical, projected_hash=digest, resumed=resumed)
