"""Replay the native read-only held route in two source trees. Read authenticated actor from stdin."""
import argparse
from collections import Counter
from contextlib import ExitStack
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from time import perf_counter
from unittest.mock import patch


def observe(args, actor):
    sys.path.insert(0, str(args.arm))
    import pymysql.cursors
    from taiko_bot.makina import held_progress, native
    from taiko_bot.portfolio.acceptance import digest
    from taiko_bot.portfolio.presentation import project_held, render_image
    from taiko_bot.runtime.player.center.taiko_db import get_taiko_db_connection
    from taiko_bot.runtime.player.center.tinfo_provider import TinfoHostProvider
    import time

    provider = TinfoHostProvider(connection_factory=get_taiko_db_connection, userdata_root=args.data / 'userdata')
    reader = native.NativeReader(provider, args.data / 'userdata', args.data / 'songs', args.state, args.growth.parent)
    counts = Counter()
    connect = sqlite3.connect

    def readonly(database, *a, **kw):
        if '?mode=ro' not in str(database):
            raise ValueError('expected a read-only native SQLite handle')
        conn = connect(database, *a, **kw)
        conn.execute('PRAGMA query_only=ON')
        conn.set_trace_callback(lambda sql: counts.update(['sqlite']))
        return conn

    def count(module, name):
        original = getattr(module, name)
        def counted(*a, **kw):
            counts[name] += 1
            return original(*a, **kw)
        return patch.object(module, name, counted)

    with ExitStack() as stack:
        stack.enter_context(patch.object(sqlite3, 'connect', readonly))
        for module, name in [(native, '_scores'), (native.NativeGrant, 'evidence_series'),
                             (native.NativeGrant, 'verify'), (pymysql.cursors.Cursor, 'execute')]:
            stack.enter_context(count(module, name))
        for line in sys.stdin:
            if line.strip() != 'measure':
                break
            counts.clear()
            start = perf_counter()
            with reader.grant(actor) as grant:
                held = grant._batch.held_sheet()
                ids = [a['actionId'] for a in held['displayActions']]
                now = int(time.time())
                statuses = held_progress.read(grant, args.growth, held['batchId'], ids, now)
                assert set(ids) == set(statuses)
                before_png = perf_counter()
                png = render_image(project_held(held, statuses), assets=args.data / 'assets')
                after_png = perf_counter()
                grant.verify()
            elapsed = perf_counter() - start
            identity = digest([grant.publication_id, held, statuses])
            print(json.dumps(dict(identity=identity, cards=len(ids), sequence=grant.sequence, pngBytes=len(png),
                                  total=elapsed, png=after_png-before_png, counts=counts)), flush=True)


def paired(args, actor):
    pinned = None
    with ExitStack() as stack:
        workers = {}
        for name, tree in [('base', args.base), ('candidate', args.candidate)]:
            proc = subprocess.Popen([sys.executable, '-I', '-B', __file__, '--arm', str(tree),
                                     '--state', str(args.state), '--data', str(args.data), '--growth', str(args.growth)],
                                    text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                    env=dict(os.environ, TAIKO_RECOMMENDATION_POLICY='r3-v1'))
            stack.callback(proc.kill)
            workers[name] = proc
            proc.stdin.write(actor + '\n')
            proc.stdin.flush()
        for i in range(args.rounds + 1):
            for name in (list(workers) if i % 2 else reversed(workers)):
                proc = workers[name]
                proc.stdin.write('measure\n')
                proc.stdin.flush()
                result = json.loads(proc.stdout.readline())
                identity = result.pop('identity')
                if pinned is None:
                    pinned = identity
                if identity != pinned:
                    raise ValueError('Publication, acknowledged goals or progress changed during measurement')
                if i:
                    print(json.dumps(dict(arm=name, round=i, **result)), flush=True)
        for proc in workers.values():
            proc.stdin.close()
            if proc.wait():
                raise RuntimeError('native comparison failed')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for item in ('arm', 'base', 'candidate', 'state', 'data', 'growth'):
        parser.add_argument('--' + item, type=Path, required=item in ('state', 'data', 'growth'))
    parser.add_argument('--rounds', type=int, default=12, choices=range(1, 31))
    args = parser.parse_args()
    if not (args.arm or (args.base and args.candidate)):
        parser.error('provide both source revisions')
    (observe if args.arm else paired)(args, sys.stdin.readline().strip())
