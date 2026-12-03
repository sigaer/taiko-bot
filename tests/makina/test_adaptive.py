"""Fixed planning inputs and transaction regressions; no QQ client or score writer."""
from collections import Counter
import sqlite3
import unittest
from unittest.mock import patch

from taiko_bot.makina.adaptive import compose, level, quotas
from taiko_bot.makina.economy import load_rules
from taiko_bot.makina.engine import GrowthEngine
from taiko_bot.makina.plan_state import history
from taiko_bot.makina.qq import parse
from taiko_bot.makina.reason_codes import NoticeCode
import test_engine as ledger_tests


def spec(chart, category, kind, stage=None, ready=None, **kwargs):
    return ledger_tests.target(category, chart, kind, action=dict(actionId=chart, chartId=chart,
        module={'score_growth': 'pb'}.get(category, category), trainingStage=stage, readiness=ready), **kwargs)


def fixture_plan(pool, focus='均衡', intensity='均衡', recent=()):
    selected, _ = compose(load_rules(), pool, {}, [], focus, intensity, recent)
    return selected


class Composition(unittest.TestCase):
    def test_profiles(self):
        pool = [spec(f'r{i}', 'replay', 'play') for i in range(6)]
        pool += [spec(f'n{i}', 'discovery', 'first') for i in range(3)]
        pool += [spec(f'p{i}', 'score_growth', 'pb') for i in range(3)]
        pool += [spec(f's{i}', 'specialist', 'progress', '进阶') for i in range(3)]
        pool += [spec(f'c{i}', 'crown', 'milestone', before=2, after=3) for i in range(2)]
        profiles = [
            ('新手', pool[:2] + pool[6:9], '探索', '轻松'),
            ('普通玩家', pool[:4] + pool[9:12], '均衡', '均衡'),
            ('活跃玩家', pool, '专项', '均衡'),
            ('高阶玩家', pool, '皇冠', '挑战'),
            ('曲库完成度较高', [s for s in pool if s['category'] != 'discovery'], '成绩', '均衡'),
        ]
        for label, choices, focus, intensity in profiles:
            picked = fixture_plan(choices, focus, intensity)
            counts = Counter(level(s) for s in picked)
            self.assertLessEqual(counts['stretch'], 2)
            self.assertGreater(counts['daily'], 0)
            self.assertEqual(len(picked), len({s['chart'] for s in picked}))
            self.assertTrue(all(s in choices for s in picked))
            self.assertEqual(picked, fixture_plan(choices, focus, intensity))
            print('fixture', label, len(choices), dict(counts), dict(Counter(s['category'] for s in picked)))

    def test_rounding_fallback_and_replay_source(self):
        self.assertEqual(quotas(7, '均衡'), dict(daily=4, growth=2, stretch=1))
        self.assertEqual(quotas(12, '挑战'), dict(daily=4, growth=6, stretch=2))
        s = spec('r', 'replay', 'play', ready='reasonable_stretch')
        self.assertEqual(level(s), 'daily')
        self.assertEqual(fixture_plan([s] * 7), [s])
        self.assertEqual(fixture_plan([]), [])
        variants = [spec('a','replay','play'),spec('b','replay','play'),spec('c','discovery','first')]
        self.assertEqual(fixture_plan(variants, '探索')[0]['chart'], 'c')
        self.assertEqual(fixture_plan(variants, recent=[('a','replay')])[0]['chart'], 'b')

    def test_preference_commands(self):
        for head, options in [('方向', ('均衡','探索','成绩','专项','皇冠')), ('强度', ('轻松','均衡','挑战'))]:
            for choice in options:
                self.assertEqual(parse(f'makina {head} {choice}').preference, choice)
        self.assertEqual(parse('makina 强度 很强').page_name, '用法')


class PlanTransactions(unittest.TestCase):
    setUp = ledger_tests.PersistentCycle.setUp
    call = ledger_tests.PersistentCycle.call
    sql = ledger_tests.PersistentCycle.sql
    normalized = ledger_tests.PersistentCycle.normalized

    def test_migrate_old_schema_and_preserve_paid_records(self):
        rows = self.call()['missions']
        self.call('accept', rows[0]['id'])
        before = self.sql('SELECT id,spec,baseline,accepted_at FROM mission WHERE accepted_at IS NOT NULL')
        with sqlite3.connect(self.path) as conn:
            for table in ('practice_preferences', 'mission_replacement_history', 'plan_generation'):
                conn.execute('DROP TABLE '+table)
        self.call('focus', preference='皇冠')
        self.call('intensity', preference='轻松')
        self.engine = GrowthEngine(self.path)
        self.assertEqual(self.call()['preferences'], ('皇冠','轻松'))
        self.assertEqual(before, self.sql('SELECT id,spec,baseline,accepted_at FROM mission WHERE accepted_at IS NOT NULL'))
        self.assertEqual(self.sql('SELECT count(*) FROM reward'), [(0,)])
        self.assertEqual(self.sql('PRAGMA foreign_key_check'), [])

    def test_two_exchanges_retry_abandon_and_refresh(self):
        self.grant.pool = [spec(str(i), 'replay', 'play') for i in range(10)]
        rows = self.call()['missions']
        first, second, third = (r['id'] for r in rows[:3])
        self.call('accept', first)
        self.assertEqual(self.call('replace', first)['notice'].code, NoticeCode.EXCHANGE_ACCEPTED)
        self.call('abandon', first)
        self.assertEqual(self.call('replace', first)['notice'].code, NoticeCode.EXCHANGED)
        self.assertEqual(self.call('replace', first)['notice'].code, NoticeCode.ALREADY_HANDLED)
        replacement = self.sql('SELECT new_id FROM mission_replacement_history')[0][0]
        self.assertEqual(self.call('replace', replacement)['notice'].code, NoticeCode.ALREADY_HANDLED)
        self.assertEqual(self.call('replace', second)['notice'].code, NoticeCode.EXCHANGED)
        self.assertEqual(self.call('replace', third)['notice'].code, NoticeCode.EXCHANGE_LIMIT)
        updated = self.call('focus', preference='专项')
        self.assertEqual(updated['weekly_replacement_count'], 2)
        self.assertEqual(sum(r['status']=='offered' for r in updated['missions']), 5)
        self.assertEqual(self.sql('SELECT status FROM mission WHERE id='+str(replacement)), [('offered',)])
        self.assertEqual(self.call()['rewards_total'], 0)

    def test_verified_challenges_only_and_easy_override(self):
        self.grant.pool = [spec(str(i),'crown','milestone',before=2,after=3) for i in range(3)]
        self.grant.pool += [spec('r'+str(i),'replay','play') for i in range(5)]
        self.grant.pool += [spec('s'+str(i),'specialist','progress','进阶') for i in range(4)]
        result = self.call('intensity', preference='挑战')
        challenges = [row for row in result['missions'] if level(row['spec'])=='stretch' and row['status']=='offered']
        self.assertEqual(len(challenges), 2)
        for row in challenges:
            self.call('accept',row['id'])
        self.now += 60
        ledger_tests.PersistentCycle.advance(self,2,[r['spec']['chart'] for r in challenges])
        self.call('settle')
        self.now += 7 * 86400
        self.call('intensity',preference='轻松')
        with self.engine.ledger.transaction() as conn:
            h = history(conn,self.grant.player_id,ledger_tests.WEEK+7*86400)
        self.assertTrue(h['boost'])
        self.assertEqual(self.sql("SELECT json_extract(snapshot,'$.effective') FROM plan_generation ORDER BY id DESC LIMIT 1"), [('轻松',)])
        self.call('intensity',preference='均衡')
        self.assertEqual(self.sql("SELECT json_extract(snapshot,'$.effective') FROM plan_generation ORDER BY id DESC LIMIT 1"), [('挑战',)])

    def test_a_started_challenge_counts_as_tried_only_after_a_verified_play(self):
        self.grant.pool = [spec(str(i),'crown','milestone',before=2,after=3) for i in range(3)]
        self.grant.pool += [spec('r'+str(i),'replay','play') for i in range(5)]
        self.grant.pool += [spec('s'+str(i),'specialist','progress','进阶') for i in range(4)]
        result = self.call('intensity', preference='挑战')
        played, idle = [row for row in result['missions'] if level(row['spec'])=='stretch']
        self.now += 60
        ledger_tests.PersistentCycle.advance(self,2,[played['spec']['chart']])

        def normalize(spec, baseline, previous, current, *clocks):
            done = spec['chart'] == played['spec']['chart']
            return dict(achieved=done, grade='A' if done else 'Unknown', reason='合成的单谱变化', occurred_at=None,
                        observed_crown=3 if done else None, reference=current['publication']+'/'+spec['chart'])

        with patch('taiko_bot.makina.evidence.normalize', normalize):
            self.call()
        self.assertEqual(self.sql(f"SELECT status FROM mission WHERE id={played['id']}"), [('completed',)])
        self.assertEqual(self.sql(f"SELECT status FROM mission WHERE id={idle['id']}"), [('offered',)])
        self.now += 8 * 86400
        self.call()
        with self.engine.ledger.transaction() as conn:
            h = history(conn,self.grant.player_id,ledger_tests.WEEK+7*86400)
        self.assertEqual((h['accepted_challenges'], h['verified_challenges']), (1, 1))

    def test_rotation_after_positive_credit_preserves_goal_and_updates_only_open_slots(self):
        self.grant.pool = [spec(str(i), 'replay', 'play') for i in range(8)]
        first, second = self.call()['missions'][:2]
        for row in (first, second):
            self.call('accept', row['id'])
        self.now += 60
        ledger_tests.PersistentCycle.advance(self, 2, [first['spec']['chart']])
        self.call('settle')
        kept = "SELECT * FROM mission WHERE status IN ('accepted','completed')"
        before = self.sql(kept)
        earned = self.sql('SELECT * FROM reward')
        self.assertTrue(earned)
        self.grant.pool = [spec('new' + str(i), 'replay', 'play') for i in range(8)]
        updated = self.call()
        self.assertEqual(before, self.sql(kept))
        self.assertEqual(earned, self.sql('SELECT * FROM reward'))
        new_offers = [r['spec'] for r in updated['missions'] if r['status'] == 'offered']
        self.assertTrue(new_offers)
        self.assertTrue(all(s in self.grant.pool for s in new_offers))
        self.assertEqual(updated['weekly_replacement_count'], 0)

    def test_concurrent_duplicate_exchange_is_one_debit(self):
        from concurrent.futures import ThreadPoolExecutor
        self.grant.pool = [spec(str(i), 'replay', 'play') for i in range(8)]
        mid = self.call()['missions'][0]['id']
        with ThreadPoolExecutor(max_workers=3) as workers:
            notices = list(workers.map(lambda n: self.call('replace', mid)['notice'].code, range(3)))
        self.assertEqual(notices.count(NoticeCode.EXCHANGED), 1)
        self.assertEqual(self.call()['weekly_replacement_count'], 1)
