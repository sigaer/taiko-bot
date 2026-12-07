"""Compare synthetic lifecycle/economy and native hot-read SQL in two source revisions.

Run under the existing memory QA wrapper; never opens a production database.
"""
import argparse
from collections import Counter
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
from unittest.mock import patch


def observe(root):
    sys.path[:0] = [str(root), str(root/'packages/taiko-application/src'), str(root/'tests/makina')]
    from experience import World
    from taiko_bot.makina import held_progress
    from taiko_bot.makina.engine import GrowthEngine
    from taiko_bot.makina.service import settle_for_sheet, sync_sheet_delivery
    from taiko_bot.portfolio.presentation import project_held

    with tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR']) as scratch:
        w = World(scratch)
        f = w.fx
        sync_sheet_delivery(f.reader, f.actor, f.player, w.engine, w.now)
        queries, connect = [], sqlite3.connect
        def traced(*args, **kwargs):
            c = connect(*args, **kwargs)
            c.set_trace_callback(queries.append)
            return c
        with f.reader.grant(f.actor) as grant:
            held = grant._batch.held_sheet()
            held = dict(held, displayActions=[dict(a, status='当前成绩', currentScore=820000)
                                             for a in held['displayActions']])
            ids = [a['actionId'] for a in held['displayActions']]
            with patch.object(sqlite3, 'connect', traced):
                facts = held_progress.read(grant, w.path, held['batchId'], ids, w.now)
                before = len(queries)
                project_held(held, facts)
                assert len(queries) == before
        tables = Counter()
        for sql in queries:
            for table in ('weekly_reward_opportunity', 'weekly_reward_budget', 'practice_target',
                          'practice_event', 'practice_observation'):
                if table in sql.lower():
                    tables[table] += 1
        with connect(w.path) as db:
            baseline = db.execute('SELECT id,baseline FROM practice_target ORDER BY id').fetchall()
        receipt = f.store.held_receipt()
        w.play()
        def settle():
            settle_for_sheet(f.reader, f.actor, f.player, w.engine, w.now)
        def economy():
            with connect(w.path) as db:
                return dict(rewards=db.execute('SELECT kind,raw,exp,sand,bond,tier FROM reward ORDER BY id').fetchall(),
                            slots=db.execute('SELECT week,COUNT(slot) FROM weekly_reward_opportunity GROUP BY week ORDER BY week').fetchall(),
                            goals=db.execute('SELECT status,COUNT(*) FROM practice_target GROUP BY status ORDER BY status').fetchall(),
                            events=db.execute('SELECT kind,COUNT(*) FROM practice_event GROUP BY kind ORDER BY kind').fetchall())
        settle()
        paid = economy()
        settle()
        assert economy() == paid
        # Reopening and crossing a week cannot pay or replace the same goal twice.
        w.engine = GrowthEngine(w.path)
        w.now += 7 * 86400
        w.publish(w.now - 5)
        settle()
        rollover = economy()
        settle()
        assert economy() == rollover
        # Closing a week may legitimately release its deferred bond/tier reward.
        # The already rewarded practice and its actual events cannot pay twice.
        assert [r for r in rollover['rewards'] if r[0] == 'PracticeReward'] == [
            r for r in paid['rewards'] if r[0] == 'PracticeReward']
        assert rollover['events'] == paid['events']
        assert f.store.held_receipt() == receipt
        with connect(w.path) as db:
            assert db.execute('SELECT id,baseline FROM practice_target ORDER BY id').fetchall() == baseline
            assert db.execute('PRAGMA integrity_check').fetchall() == [('ok',)]
            assert db.execute('PRAGMA foreign_key_check').fetchall() == []
        return dict(hotRead=dict(sqlStatements=len(queries), tables=dict(tables), cards=len(ids),
                                projectionQueries=len(queries)-before), economy=paid, afterRollover=rollover,
                    originalBaselinesPreserved=True, receiptPreserved=True, duplicatePayment=False,
                    reopenedAcrossWeek=True)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--arm', type=Path)
    p.add_argument('--base', type=Path)
    p.add_argument('--candidate', type=Path)
    p.add_argument('--out', type=Path)
    args = p.parse_args()
    if not os.environ.get('QA_RUN_ID'):
        p.error('use the memory QA wrapper')
    if args.arm:
        print(json.dumps(observe(args.arm)))
    else:
        outputs = {}
        for label, root in (('baseline', args.base), ('candidate', args.candidate)):
            outputs[label] = json.loads(subprocess.check_output(
                [sys.executable, '-IB', __file__, '--arm', str(root)], text=True))
        assert outputs['baseline'] == outputs['candidate'], outputs
        outputs['identical'] = True
        args.out.write_text(json.dumps(outputs, ensure_ascii=False, indent=2) + '\n')
        print(json.dumps(outputs))
