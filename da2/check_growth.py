"""Aggregate-only QA of an already promoted PostgreSQL runtime. Run as a separate process."""
import argparse
from collections import Counter
from contextlib import contextmanager
import json
import os
from pathlib import Path
from uuid import UUID, uuid4

from psycopg2.extras import register_default_jsonb

from .growth_acceptance import require, stage
from .db import laboratory, transaction
from .engine import fingerprint
from .growth_promote import _projection
from .runtime import activate, run_id, session
from .shards import COLUMNS

DOMAINS = {'portfolio': 'portfolio', 'practice': 'score'}


def _inventory(conn, family, source, stats):
    domain = DOMAINS[family]
    with transaction(conn, domain, 'loader') as cur:
        cur.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
        cur.execute(f"""
            SELECT p.partition_key,p.status,s.scope_key,s.logical_hash,
                   (SELECT sum(t.row_count) FROM {domain}.shard_table t
                    WHERE (t.run_id,t.partition_key)=(p.run_id,p.partition_key))
            FROM {domain}.partition p LEFT JOIN {domain}.shard s USING(run_id,partition_key)
            WHERE p.run_id=%s AND p.partition_key LIKE %s ORDER BY p.partition_key
        """, (source, family + '/%'))
        rows = cur.fetchall()
    require(rows, 'missing_partitions')
    stats['partitions'] = len(rows)
    for _, status, *_ in rows:
        stats['source_' + status] += 1
    stats['source_rows'] = sum(int(row[4] or 0) for row in rows)
    return rows


def _projection_check(family, source, row, stats):
    key, status, scope, logical, expected = row
    require(status == 'verified' and scope and logical, 'unverified_source')
    domain = DOMAINS[family]
    with session(domain, readonly=True) as cur:
        cur.execute("SELECT set_config('taiko.scope_key',%s,true)", (scope,))
        cur.execute(f"""SELECT source_run::text,partition_key,logical_hash,rows,projected_hash
                        FROM {domain}.live_shard_source WHERE scope_key=%s""", (scope,))
        receipt = cur.fetchone()
        require(receipt and receipt[:4] == (source, key, logical, int(expected or 0)), 'source_receipt')

        def records(name):
            order = ' ORDER BY rowid' if name in ('batches', 'events') else ''
            with cur.connection.cursor(name='qa_projection') as stream:
                register_default_jsonb(stream, loads=lambda raw: raw)
                stream.itersize = 8
                fields = ','.join(COLUMNS[family][name])
                stream.execute(f'SELECT {fields} FROM {domain}.live_{name}{order}')
                yield from _projection(family, name, stream)

        actual = fingerprint({name: records(name) for name in COLUMNS[family]})
        require(actual == receipt[3:], 'projection_hash')
        stats['verified_rows'] += actual[0]
        stats['verified_partitions'] += 1


def _check_family(conn, family, source, hidden, report, errors, deliveries, probes):
    from .growth_acceptance import check_batches, check_evidence
    from .growth import enrolled

    stats = report[family] = Counter()
    rows = _inventory(conn, family, source, stats)
    expected_players = set()
    for row in rows:
        with stage(errors, family):
            _projection_check(family, source, row, stats)
            scope = row[2]
            if family == 'portfolio':
                if check_batches(hidden, scope, stats, deliveries, probes):
                    expected_players.add(scope)
            else:
                check_evidence(hidden, scope, stats, probes)
            stats['business_partitions'] += 1
    if family == 'portfolio':
        require(set(enrolled()) == expected_players, 'enrollment')


@contextmanager
def _independent(conn, domains):
    # All mutation probes run in a fresh UUID. Never accept a caller-supplied
    # target for writes, even when the original is itself a rehearsal dataset.
    from .growth_rules import FILES, rule

    original = os.environ['TAIKO_DA2_RUN_ID']
    isolated = str(uuid4())
    require(isolated != run_id(), 'runtime_collision')
    for domain in sorted(domains):
        rules = None
        if domain == 'growth':
            rules = {name: json.dumps(rule(name), ensure_ascii=False).encode() for name in FILES}
        activate(conn, domain, isolated, rules=rules)
    try:
        os.environ['TAIKO_DA2_RUN_ID'] = isolated
        yield
    finally:
        os.environ['TAIKO_DA2_RUN_ID'] = original


def check(*, portfolio_run=None, practice_run=None, ledger_run=None, delivery_delta=None, read_only=False):
    from .growth_acceptance import check_ledger
    from .growth_trial import trial, trade_trial

    sources = {key: str(UUID(str(value))) for key, value in (
        ('portfolio', portfolio_run), ('practice', practice_run), ('growth', ledger_run)) if value}
    require(sources and run_id() and run_id() not in sources.values(), 'distinct_active_runtime')
    hidden = Path(os.environ['DA2_TEST_SOCKET']) / 'unmounted-growth-qa'
    require(not hidden.exists() and not hidden.is_symlink(), 'legacy_path_visible')
    errors, deliveries, probes = Counter(), {}, {}
    report = {'errors': errors}
    with laboratory() as conn:
        if delivery_delta:
            from .delivery_delta import verified
            require(len(sources)==3, 'incomplete_baseline')
            proofs=verified(conn, delivery_delta, portfolio_run, practice_run)
            report['receipt_delta']={'run':delivery_delta,'verified':len(proofs)}
            deliveries.update(proofs)
        for family, source in sources.items():
            with stage(errors, family):
                if family == 'growth':
                    stats = report['growth'] = Counter()
                    check_ledger(conn, hidden, source, stats, errors, probes,
                                 deliveries if 'portfolio' in sources else None)
                else:
                    _check_family(conn, family, source, hidden, report, errors, deliveries, probes)
        if not read_only:
            stats = report['isolated_writes'] = Counter()
            with stage(errors, 'isolated'):
                with _independent(conn, {DOMAINS.get(name, name) for name in sources}):
                    for family, source in sources.items():
                        with stage(errors, 'isolated.' + family):
                            require(family in probes, 'no_replayable_record')
                            trial(conn, hidden, family, source, probes[family], stats)
            if 'growth' in sources and report['growth']['verified_tables']:
                with stage(errors, 'isolated.purchase'), _independent(conn, {'growth'}):
                    trade_trial(conn, hidden, sources['growth'], stats)
    require(not hidden.exists() and not hidden.is_symlink(), 'legacy_directory_created')
    report['passed'] = not errors
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('portfolio', 'practice', 'ledger'):
        parser.add_argument('--' + name + '-run')
    parser.add_argument('--read-only', action='store_true', help='omit mutation probes')
    parser.add_argument('--delivery-delta',help='Separate proof run for out-of-scope first deliveries')
    args = parser.parse_args()
    from .ops.deny_legacy import guard
    attempts = guard()
    try:
        report = check(**vars(args))
    except Exception as error:
        report = {'passed': False, 'errors': {'startup.' + type(error).__name__: 1}}
    report["denied_attempts"] = dict(attempts)
    if attempts:
        report["passed"] = False
    print(json.dumps(report, sort_keys=True))
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
