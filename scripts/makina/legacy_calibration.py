"""Administrative aggregate-only read of existing native account selections.

Run with the existing memory/run_dev.sh wrapper and the production interpreter.
Scores are consumed exclusively through NativeReader grants. This does not issue
or simulate QQ requests, mutate bindings, create profiles, or retain score rows.
Only cohort aggregates leave the process; small cohorts are suppressed.
"""
from collections import Counter
import argparse
import json
from pathlib import Path
import sqlite3
import signal
import sys
from time import monotonic

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def connection():
    from taiko_bot.runtime.player.center.taiko_db import get_taiko_db_connection
    conn = get_taiko_db_connection()
    with conn.cursor() as cursor:
        cursor.execute('SET SESSION TRANSACTION READ ONLY')
    return conn


def principals(limit):
    conn = connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute('SELECT COUNT(DISTINCT qq) FROM bind')
            total = cursor.fetchone()[0]
            # Hash ordering avoids privileging registration time or principal
            # prefixes if the explicit time/size budget cuts the cohort short.
            cursor.execute('SELECT DISTINCT qq FROM bind ORDER BY SHA2(qq,256) LIMIT %s', (limit,))
            return total, [row[0] for row in cursor.fetchall()]
    finally:
        conn.rollback()
        conn.close()


def safe_counts(counts, minimum=10):
    result = {str(key): value if value >= minimum else 'suppressed(<10)'
              for key, value in sorted(counts.items()) if value}
    if any(0 < value < minimum for value in counts.values()):
        # Complementary suppression prevents a known cohort total revealing
        # the size of the sole small source/recovery category by subtraction.
        large = [(value, str(key)) for key, value in counts.items() if value >= minimum]
        if large:
            result[min(large)[1]] = 'suppressed(complementary)'
    return result


def quantiles(values):
    if len(values) < 10:
        return {'count': 'suppressed(<10)', 'percentiles': None}
    ordered = sorted(values)
    result = {}
    for p in (10, 25, 50, 75, 90):
        position = (len(ordered) - 1) * p / 100
        lower = int(position)
        fraction = position - lower
        result[f'P{p}'] = round(ordered[lower] * (1 - fraction) + ordered[min(lower + 1, len(ordered)-1)] * fraction, 2)
    return {'count': len(values), 'percentiles': result}


def run(args):
    from taiko_bot.makina.native import NativeReader, NativeReadError
    from taiko_bot.makina.legacy_snapshot import snapshot
    from taiko_bot.makina.legacy_history import recover
    from taiko_bot.runtime.player.center.tinfo_provider import TinfoHostProvider

    started = monotonic()
    total, actors = principals(args.max_accounts)
    metrics = {key: [] for key in ('charts', 'songs', 'clear', 'fc', 'df')}
    coverages = {key: Counter() for key in metrics}
    sources, courses, failures, recovery = Counter(), Counter(), Counter(), Counter()
    seen, observed, visited = set(), 0, 0
    stopping = False

    def stop_after_current(_number, _frame):
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGINT, stop_after_current)
    signal.signal(signal.SIGTERM, stop_after_current)
    dbpath = args.center / 'storage/makina/growth.sqlite3'
    ledger = sqlite3.connect(dbpath.as_uri() + '?mode=ro', uri=True)
    ledger.execute('PRAGMA query_only=ON')
    try:
        for actor in actors:
            if stopping or monotonic() - started > args.max_seconds:
                break
            visited += 1
            if visited % 100 == 0:
                print(json.dumps({'visited_principals': visited, 'verified_players': observed}), file=sys.stderr, flush=True)
            try:
                provider = TinfoHostProvider(connection_factory=connection, userdata_root=args.center / 'userdata')
                binding = provider.native_binding(actor)
                if binding.player_id in seen:
                    failures['duplicate_selected_account'] += 1
                    continue
                reader = NativeReader(provider, args.center / 'userdata', args.center / 'songs',
                                      makina_root=args.center / 'storage/makina')
                with reader.grant(actor) as grant:
                    current = snapshot(grant)
                    first = ledger.execute('SELECT first_publication FROM player WHERE player=?', (grant.player_id,)).fetchone()
                    if first:
                        recovered = recover(grant, json.loads(first[0]))
                        recovery['restorable' if recovered is not None else 'adoption_required'] += 1
                    else:
                        recovery['no_existing_makina_profile'] += 1
                    grant.verify()
                    seen.add(grant.player_id)
                    observed += 1
                    sources[grant.source] += 1
                    for key in metrics:
                        state = current['coverage'][key]
                        coverages[key][state] += 1
                        value = current['metrics'][key]
                        if state != 'unavailable' and type(value) is int:
                            metrics[key].append(value)
                    for course, count in current.get('courses', {}).items():
                        if count > 0:
                            courses[str(course)] += 1
            except NativeReadError as error:
                failures['native_' + error.code] += 1
            except Exception:
                # Neither exception repr nor chained tracebacks are safe to
                # export: database/publication diagnostics may contain IDs.
                failures['read_failed'] += 1
    finally:
        ledger.close()
    return {
        'schema': 'makina-legacy-calibration-v1',
        'method': 'existing current native bindings; NativeReader leases; distinct players; no mutation',
        'population_principals': total, 'principal_limit': args.max_accounts,
        'visited_principals': visited, 'distinct_verified_players': observed,
        'complete_scan': visited == total,
        'stopped_by_signal': stopping,
        'quantile_method': 'linear interpolation; excludes unavailable; no unavailable-as-zero',
        'metrics': {key: quantiles(values) for key, values in metrics.items()},
        'metric_coverage': {key: safe_counts(values) for key, values in coverages.items()},
        'sources': safe_counts(sources),
        'courses_with_positive_records': safe_counts(courses),
        'failures': safe_counts(failures), 'first_publication_recovery': safe_counts(recovery),
        'privacy': 'no identifiers, raw rows, individual examples or cohort cross-tabs; cells below 10 suppressed',
        'elapsed_seconds': round(monotonic() - started, 1),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--center', type=Path, default=Path('/home/sigaer/taiko'))
    parser.add_argument('--max-accounts', type=int, default=500)
    parser.add_argument('--max-seconds', type=int, default=180)
    args = parser.parse_args()
    if not 1 <= args.max_accounts <= 10000 or not 1 <= args.max_seconds <= 1800:
        parser.error('invalid explicit analysis budget')
    try:
        result = run(args)
    except Exception:
        print(json.dumps({'status': 'unavailable', 'reason': 'read-only calibration unavailable; no private diagnostics exported'}))
        raise SystemExit(1)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
