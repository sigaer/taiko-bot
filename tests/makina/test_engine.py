"""Synthetic persistence and lifecycle contracts; score semantics are exercised at the real QQ boundary too."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import datetime, timezone
from pathlib import Path
import os
import sqlite3
import stat
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from taiko_bot.makina.engine import GrowthEngine, week_start


START = int(datetime(2026, 12, 1, 2, tzinfo=timezone.utc).timestamp())
WEEK = week_start(START)


def target(category, chart, kind, **fields):
    return dict(category=category, chart=chart, title=chart, kind=kind, family=chart,
                behavior_category=fields.pop('behavior_category', category), **fields)


def fake_grant(player='native-1'):
    return SimpleNamespace(
        player_id=player, source='wahlap', lineage=('wahlap', player, ()), sequence=1,
        publication_id='p1', previous_publication_id=None, fingerprint='f1', catalog_revision='catalog-1',
        pool=[target('replay', 'r', 'play'), target('discovery', 'd', 'first'),
              target('score_growth', 's', 'pb'), target('specialist', 't', 'basic'),
              target('crown', 'c', 'milestone', before=0, after=1),
              target('commission', 'commission-chart', 'daily', behavior_category='score_growth',
                     action={'readiness': 'ready_now'})],
        delisted=set(), superseded=set(), grade='A', achieved=set(), when=None, observed_crown=1)


class PersistentCycle(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        scratch = stack.enter_context(tempfile.TemporaryDirectory(dir=os.environ.get('QA_RUN_TMPDIR')))
        self.path = Path(scratch) / 'growth.sqlite'
        self.engine = GrowthEngine(self.path)
        self.grant = fake_grant()
        self.now = START
        owners = {
            # This fixture tests Journey orchestration, not native score input.
            # Legacy's native path and economic isolation have dedicated tests.
            'legacy.reconcile': lambda *args, **kwargs: {},
            'candidates.list_candidates': lambda grant: [s for s in grant.pool if s['chart'] not in grant.delisted],
            'candidates.invalid_reason': lambda spec, grant: '曲目已下架' if spec['chart'] in grant.delisted else None,
            'evidence.capture': lambda spec, grant: dict(sequence=grant.sequence, publication=grant.publication_id),
            'evidence.accept_reason': lambda spec, obs: None,
            'evidence.advance': lambda previous, current: current,
            'evidence.superseded_reason': lambda spec, grant: '接受前目标已达成' if spec['chart'] in grant.superseded else None,
            'evidence.window_exhausted': lambda spec, accepted, latest, end: False,
            'evidence.normalize': self.normalized,
        }
        for name, func in owners.items():
            stack.enter_context(patch('taiko_bot.makina.' + name, func))

    def normalized(self, spec, baseline, previous, current, accepted, start, end, now, resumed=None):
        when = self.grant.when
        opened = when and (accepted.timestamp() < when if resumed is None else resumed.timestamp() <= when)
        ok = (spec['chart'] in self.grant.achieved and current['sequence'] > baseline['sequence'] and when
              and opened and when < end.timestamp())
        return dict(achieved=bool(ok), grade=self.grant.grade, reason='合成的单谱变化',
                    occurred_at=datetime.fromtimestamp(when, timezone.utc).isoformat() if when else None,
                    observed_crown=self.grant.observed_crown if spec['category'] == 'crown' else None,
                    reference=current['publication'] + '/' + spec['chart'])

    def call(self, verb='view', mid=None, **kw):
        return self.engine.execute(self.grant, verb, mid, now=self.now, validate=kw.pop('validate', lambda: None), **kw)

    def advance(self, seq, achieved, when=None):
        self.grant.previous_publication_id = self.grant.publication_id
        self.grant.sequence = seq
        self.grant.publication_id = f'p{seq}'
        self.grant.fingerprint = f'f{seq}'
        self.grant.achieved = set(achieved)
        self.grant.when = when if when is not None else self.now
        self.now += 1

    def accept_all(self):
        rows = self.call()['missions']
        for row in rows:
            self.call('accept', row['id'])
        return rows

    def sql(self, query):
        conn = sqlite3.connect(self.path)
        try:
            return conn.execute(query).fetchall()
        finally:
            conn.close()

    def test_recommendation_refresh_preserves_accepted_baseline_and_is_idempotent(self):
        initial = self.call()
        accepted = next(row for row in initial['missions'] if row['spec']['category'] == 'replay')
        self.call('accept', accepted['id'])
        baseline = self.sql(f"SELECT baseline FROM mission WHERE id={accepted['id']}")
        self.grant.pool = [dict(spec, chart=spec['chart'] + '-new', family=spec['family'] + '-new')
                           for spec in self.grant.pool]
        result = self.call()
        self.assertEqual(self.sql(f"SELECT baseline FROM mission WHERE id={accepted['id']}"), baseline)
        self.assertEqual(next(row['status'] for row in result['missions'] if row['id'] == accepted['id']), 'accepted')
        self.assertEqual(result['profile'], initial['profile'])
        snapshot = self.sql('SELECT id,status FROM mission ORDER BY id')
        self.call()
        self.assertEqual(self.sql('SELECT id,status FROM mission ORDER BY id'), snapshot)

    def test_recommendation_refresh_cannot_change_an_earned_week(self):
        rows = self.accept_all()
        self.now += 60
        self.advance(2, [row['spec']['chart'] for row in rows])
        self.call('settle')
        before = self.sql('SELECT id,status FROM mission ORDER BY id')
        result = self.call()
        self.assertEqual(self.sql('SELECT id,status FROM mission ORDER BY id'), before)

    def test_abandoning_an_already_completed_practice_does_not_claim_it_was_abandoned(self):
        from taiko_bot.makina.reason_codes import NoticeCode
        row = self.call()['missions'][0]
        with sqlite3.connect(self.path) as db:
            db.execute("UPDATE mission SET status='completed' WHERE id=?", (row['id'],))
        result = self.call('abandon', row['id'])
        self.assertEqual(result['notice'].code, NoticeCode.ALREADY_HANDLED)
        self.assertEqual(self.sql(f"SELECT status FROM mission WHERE id={row['id']}"), [('completed',)])

    def test_isolation_abort_and_concurrent_settlement(self):
        rows = self.accept_all()
        self.now += 60
        self.advance(2, [row['spec']['chart'] for row in rows])
        # Every request settles, so every request must also abort as a whole.
        for verb in ('view', 'settle'):
            invocations = iter([True, False])

            def check():
                if not next(invocations):
                    raise ValueError('Publication changed before COMMIT')

            with self.assertRaisesRegex(ValueError, 'before COMMIT'):
                self.call(verb, validate=check)
            self.assertEqual(self.sql('SELECT COUNT(*) FROM reward'), [(0,)])
            self.assertEqual(self.sql('SELECT COUNT(*) FROM evidence_event'), [(0,)])
            self.assertEqual(self.sql('SELECT COUNT(*) FROM achievement_unlock'), [(0,)])
            self.assertEqual(self.sql('SELECT COUNT(*) FROM inventory_entitlement'), [(0,)])
        with ThreadPoolExecutor(max_workers=5) as pool:
            outcomes = list(pool.map(lambda turn: self.call('settle' if turn % 2 else 'view'), range(5)))
        self.assertEqual(sum('practice_1' in row['added'] for row in outcomes), 1)
        self.assertEqual(self.sql('SELECT DISTINCT legacy_verified FROM achievement_unlock'), [(0,)])
        self.assertEqual({row['profile']['exp'] for row in outcomes}, {100})
        self.assertEqual(self.engine.rebuild('native-1'), dict(exp=100, sand=80, bond=0))
        self.assertEqual(self.sql('SELECT COUNT(*) FROM reward WHERE tier IS NOT NULL'), [(5,)])
        self.assertEqual(self.sql('SELECT COUNT(*) FROM evidence_event'), [(6,)])
        self.assertEqual(self.sql('SELECT COUNT(DISTINCT rule_version) FROM reward'), [(1,)])
        with sqlite3.connect(self.path) as db:
            with self.assertRaisesRegex(sqlite3.IntegrityError, 'immutable'):
                db.execute('DELETE FROM reward')
        first_page = self.call(page=1, page_size=2)['history']
        next_page = self.call(page=2, page_size=2)['history']
        self.assertLess(first_page[-1]['id'], next_page[0]['id'])
        self.grant = fake_grant('native-2')
        result = self.call('accept', rows[0]['id'])
        self.assertEqual(result['profile']['exp'], 0)
        self.assertEqual({row['status'] for row in result['missions']}, {'offered'})
        self.assertEqual(result['rewards_total'], 0)

    @unittest.skipUnless(hasattr(os, 'fork'), 'SQLite crash recovery uses fork on supported QA hosts')
    def test_process_termination_leaves_no_partial_reward_or_cursor(self):
        rows = self.accept_all()
        self.now += 60
        self.advance(2, [row['spec']['chart'] for row in rows])
        child = os.fork()
        if child == 0:
            checks = iter((False, True))

            def interrupt():
                if next(checks):
                    os._exit(73)
            try:
                self.call('settle', validate=interrupt)
            finally:
                os._exit(74)
        _, status = os.waitpid(child, 0)
        self.assertEqual(os.waitstatus_to_exitcode(status), 73)
        self.engine = GrowthEngine(self.path)
        self.assertEqual(self.sql('SELECT COUNT(*) FROM reward'), [(0,)])
        self.assertEqual(self.sql('SELECT COUNT(*) FROM evidence_event'), [(0,)])
        self.assertEqual(self.call()['profile']['exp'], 100)
        self.assertEqual(self.call('settle')['profile']['exp'], 100)

    def test_grace_close_and_compensated_late_play_with_frozen_rule(self):
        rows = self.accept_all()
        old_end = WEEK + 7 * 86400
        self.now = old_end + 300
        self.advance(2, ['r', 'd', 's', 'commission-chart'], when=old_end-10)
        during_grace = self.call('settle')
        self.assertEqual(during_grace['cycle']['start'], old_end)
        self.assertGreater(during_grace['profile']['exp'], 0)
        self.assertEqual(during_grace['profile']['bond'], 0)
        self.now = old_end + 86400
        self.assertEqual(self.call('settle')['profile']['bond'], 2)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM reward WHERE kind='WeeklyBond'"), [(1,)])
        self.grant.observed_crown = 3
        self.advance(3, [row['spec']['chart'] for row in rows], when=old_end-1)
        result = self.call('settle')
        self.assertEqual((result['profile']['exp'], result['profile']['bond']), (100, 4))
        self.assertEqual(self.sql("SELECT MAX(stage) FROM crown_milestone"), [(3,)])
        self.assertEqual(self.sql("SELECT COUNT(*) FROM reward WHERE kind='CompensationBond'"), [(1,)])
        self.assertTrue(self.sql("SELECT reference FROM reward WHERE kind='CompensationTier'"))
        self.engine = GrowthEngine(self.path)
        self.call('settle')
        rebuilt = self.engine.rebuild('native-1')
        self.assertEqual(rebuilt, dict(exp=100, sand=80, bond=4))
        with sqlite3.connect(self.path) as conn:
            conn.execute('DELETE FROM profile')
        self.assertEqual(self.engine.repair_profile(self.grant, validate=lambda: None), rebuilt)
        restored = self.call()['profile']
        self.assertEqual(tuple(restored[key] for key in rebuilt), tuple(rebuilt.values()))

    def test_abandonment_retains_budget_and_invalidation_changes_only_remaining_slots(self):
        self.grant.pool += [target('replay', f'r{i}', 'play') for i in range(1, 9)]
        result = self.call()
        orig = result['cycle']['raw_cap']
        replay = [row for row in result['missions'] if row['spec']['category'] == 'replay']
        self.assertEqual(len(replay), 5)
        self.call('abandon', replay[0]['id'])
        self.assertEqual(self.call()['cycle']['raw_cap'], orig)
        self.grant.delisted.add(replay[1]['spec']['chart'])
        self.now += 20
        self.advance(2, [])
        replaced = self.call('settle')
        self.assertEqual(replaced['cycle']['raw_cap'], orig)
        self.assertEqual(sum(m['status'] == 'replaced' for m in replaced['missions']), 1)
        self.assertEqual(replaced['missions'][-1]['status'], 'offered')
        self.grant.delisted.update(['c','d','t'])
        self.advance(3, [])
        reduced = self.call('settle')
        self.assertLess(reduced['cycle']['raw_cap'], orig)
        self.assertEqual((reduced['cycle']['original_cap'], reduced['cycle']['cycle_quality']), (orig, 'full'))
        self.assertEqual(sum(m['status'] == 'invalid' for m in reduced['missions']), 3)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM activity WHERE kind='CycleBudgetAdjusted'"), [(3,)])
        self.assertEqual(self.sql("SELECT COUNT(*) FROM crown_milestone"), [(0,)])

    def test_private_schema_rejects_symlinks_and_cross_behavior_commission(self):
        self.grant.pool = [
            target('replay', 'r', 'play'), target('commission', 'r', 'daily', behavior_category='score_growth'),
            target('score_growth', 's', 'pb'), target('commission', 's', 'growth', behavior_category='score_growth'),
        ]
        issued = [r['spec'] for r in self.call()['missions']]
        self.assertEqual([r['chart'] for r in issued], ['r', 's'])
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        unsafe = self.path.with_name('linked.sqlite')
        unsafe.symlink_to(self.path)
        with self.assertRaisesRegex(ValueError, 'Makina'):
            GrowthEngine(unsafe).execute(self.grant, now=self.now, validate=lambda: None)

    def test_first_late_request_closes_before_compensation(self):
        rows = self.accept_all()
        self.now = WEEK + 8 * 86400 + 45
        self.advance(2, [row['spec']['chart'] for row in rows], when=WEEK + 7 * 86400 - 1)
        self.call('settle')
        self.assertEqual(self.sql("SELECT kind, bond FROM reward WHERE bond>0"), [('CompensationBond', 4)])
        self.assertEqual(self.sql("SELECT COUNT(*) FROM reward WHERE kind='CompensationTier'"), [(5,)])
        self.assertEqual(self.sql("SELECT COUNT(*) FROM activity WHERE kind='CycleClosed'"), [(1,)])

    def test_practices_start_when_issued_and_any_request_settles_them(self):
        from taiko_bot.makina.reason_codes import NoticeCode
        first = self.call()
        self.assertEqual((first['settled'], first['settled_charts']), (0, []))
        self.assertEqual(self.sql("SELECT DISTINCT status, accepted_at, baseline IS NOT NULL FROM mission"),
                         [('offered', START, 1)])
        self.assertEqual(self.sql("SELECT COUNT(*) FROM activity WHERE kind='MissionAccepted'"), [(0,)])
        self.now += 60
        self.advance(2, ['s', 'commission-chart'])
        after = self.call()
        states = {row['spec']['chart']: row['status'] for row in after['missions']}
        self.assertEqual({chart for chart, status in states.items() if status == 'completed'}, {'s', 'commission-chart'})
        self.assertEqual((after['notice'].code, after['notice'].completed), (NoticeCode.SETTLED, 2))
        self.assertEqual((after['settled'], after['settled_charts']), (2, ['commission-chart', 's']))
        self.assertGreater(after['rewards_total'], 0)
        again = self.call()
        self.assertEqual((again['settled'], again['settled_charts']), (0, ['commission-chart', 's']))
        self.assertEqual(again['notice'].code, NoticeCode.NONE)
        self.assertEqual(again['profile'], after['profile'])

    def test_a_practice_that_could_not_start_is_superseded_not_paid(self):
        with patch('taiko_bot.makina.evidence.accept_reason', lambda spec, obs: '成绩起点不足' if spec['chart'] == 's' else None):
            rows = self.call()['missions']
            score = next(row for row in rows if row['spec']['chart'] == 's')
            self.assertEqual(self.sql(f"SELECT accepted_at, baseline FROM mission WHERE id={score['id']}"), [(None, None)])
            self.grant.superseded.add('s')
            self.now += 60
            self.advance(2, ['s', 'commission-chart'])
            after = self.call()
        states = {row['spec']['chart']: row['status'] for row in after['missions']}
        self.assertEqual((states['s'], states['commission-chart']), ('invalid', 'completed'))
        self.assertEqual(self.sql("SELECT COUNT(*) FROM evidence_event WHERE mission_id=" + str(score['id'])), [(0,)])

    def test_a_goal_met_without_a_verifiable_play_hands_its_slot_on(self):
        rows = self.call()['missions']
        score = next(row for row in rows if row['spec']['chart'] == 's')
        self.grant.superseded.add('s')
        self.now += 60
        self.advance(2, [])
        after = self.call()
        self.assertEqual(next(row['status'] for row in after['missions'] if row['id'] == score['id']), 'invalid')
        self.assertEqual((after['settled'], after['rewards_total']), (0, 0))
        self.assertEqual(self.sql("SELECT COUNT(*) FROM activity WHERE kind='CycleBudgetAdjusted'"), [(1,)])

    def test_keeping_a_started_practice_does_not_move_its_baseline(self):
        row = self.call()['missions'][0]
        frozen = self.sql(f"SELECT accepted_at, baseline FROM mission WHERE id={row['id']}")
        self.now += 30
        self.advance(2, [])
        self.call('accept', row['id'])
        self.assertEqual(self.sql(f"SELECT status FROM mission WHERE id={row['id']}"), [('accepted',)])
        self.assertEqual(self.sql(f"SELECT accepted_at, baseline FROM mission WHERE id={row['id']}"), frozen)

    def test_a_reissued_goal_keeps_its_play_window_and_a_new_goal_starts_now(self):
        self.call()
        replay = dict(target('replay', 'r', 'play'), action={'actionId': 'second-receipt'})
        self.grant.pool = [replay, target('replay', 'fresh', 'play')]
        self.now += 60
        self.advance(2, [])
        self.call()
        rows = self.sql("SELECT json_extract(spec,'$.chart'), accepted_at, json_extract(baseline,'$.sequence'), "
                        "json_extract(observation,'$.sequence'), replaces FROM mission WHERE status='offered' ORDER BY id")
        self.assertEqual([row[:4] for row in rows], [('r', START, 1, 2), ('fresh', self.now, 2, 2)])
        self.assertEqual(self.sql("SELECT status FROM mission WHERE json_extract(spec,'$.chart')='r' ORDER BY id"),
                         [('replaced',), ('offered',)])
        self.advance(3, ['r'], when=START + 30)
        self.assertEqual(self.call()['settled_charts'], ['r'])

    def test_a_score_update_without_a_new_sheet_keeps_the_plan(self):
        rows = self.call()['missions']
        self.grant.pool = []
        self.now += 60
        self.advance(2, ['r'])
        after = self.call()
        self.assertEqual(sorted(row['status'] for row in after['missions']), ['completed'] + ['offered'] * (len(rows) - 1))
        self.assertEqual(self.sql("SELECT COUNT(*) FROM activity WHERE kind='CycleBudgetAdjusted'"), [(0,)])

    def test_old_delisting_without_effective_date_cannot_pay(self):
        rows = self.accept_all()
        crown = next(row for row in rows if row['spec']['category'] == 'crown')
        self.grant.delisted.add('c')
        self.now = WEEK + 7 * 86400 + 45
        self.advance(2, ['c'], when=WEEK + 7 * 86400 - 10)
        self.call('settle')
        self.assertEqual(self.sql('SELECT grade,achieved FROM evidence_event WHERE mission_id=' + str(crown['id'])),
                         [('Unknown', 0)])
        self.assertEqual(self.sql('SELECT COUNT(*) FROM crown_milestone'), [(0,)])

    def test_receipt_conflicts_after_restart(self):
        self.call()
        self.advance(2, [])
        self.call()
        self.engine = GrowthEngine(self.path)
        self.grant.fingerprint = 'different'
        with self.assertRaisesRegex(ValueError, 'Publication'):
            self.call()
        self.grant.fingerprint = 'f2'
        self.advance(3, [])
        self.grant.previous_publication_id = 'fork'
        with self.assertRaisesRegex(ValueError, 'Publication'):
            self.call()
        self.grant = fake_grant()
        with self.assertRaisesRegex(ValueError, 'Publication'):
            self.call()

    def test_unknown_and_foreign_databases(self):
        rows = self.accept_all()
        self.now += 60
        self.grant.grade = 'Unknown'
        self.advance(2, [r['spec']['chart'] for r in rows])
        output = self.call('settle')
        self.assertEqual(output['profile']['exp'], 0)
        self.assertEqual({m['grade'] for m in output['missions']}, {'Unknown'})
        path = self.path.with_name('foreign.sqlite')
        with sqlite3.connect(path) as foreign:
            foreign.execute('CREATE TABLE binding(id INTEGER)')
        with self.assertRaisesRegex(ValueError, 'Makina'):
            GrowthEngine(path).execute(self.grant, now=self.now, validate=lambda: None)
        with sqlite3.connect(path) as foreign:
            self.assertEqual(foreign.execute('SELECT name FROM sqlite_master').fetchall(), [('binding',)])
