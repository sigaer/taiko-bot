"""Cross-period A/B/C/E journeys. Only synthetic source inputs and acknowledged public commands."""
import asyncio
from collections import Counter
import json
import os
import tempfile
from types import SimpleNamespace
import unittest

from experience import iso
from experience_r2 import DAY, Room
from experience_r2c_world import START, Studio
from taiko_bot.makina import goal_rewards, progress_index, visits
from taiko_bot.makina.engine import GrowthEngine
from taiko_bot.makina.native import NativeReadError
from taiko_bot.makina.release_calendar import ANCHOR
from taiko_bot.makina.reward_weeks import WEEK
from taiko_bot.makina.service import handle_text
from taiko_bot.makina.shared_experience_evidence import verify
from taiko_bot.makina.shared_experience_query import _FACTS
from taiko_bot.portfolio.outcomes import CUMULATIVE, row_chart_id


class OwnerJourneys(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR'])
        self.addCleanup(temp.cleanup)
        self.root, self.serial = temp.name, 0
        self.inputs = {}

    def rows(self, query, *args):
        with self.w.engine.ledger.snapshot() as conn:
            return [tuple(row) for row in conn.execute(query, args)]

    def balance(self, **expected):
        actual = Studio.totals(self.w)
        self.assertEqual({field: actual[field] for field in expected}, expected)

    def review(self, kind):
        # One active period of this kind, plus any empty chapters built for the anniversary.
        data = self.rows('SELECT payload FROM makina_review WHERE kind=? ORDER BY start_at', kind)
        return json.loads(data[0][0])

    def read_facts(self):
        """Recheck the proof and compare every counter with its source Publication."""
        w, verified = self.w, {}
        with w.fx.reader.grant(w.fx.actor) as grant, w.engine.ledger.snapshot() as conn:
            self.assertTrue(progress_index.audit(conn, w.fx.player, w.engine.rules, deep=True))
            for row in conn.execute(_FACTS + '1=1 ORDER BY e.id', (w.fx.player,)):
                if row['kind'] == 'goal' and not goal_rewards.counts(json.loads(row['spec'])):
                    self.assertEqual(json.loads(row['spec'])['behavior_category'], 'replay')
                    continue
                fact = verify(row, grant=grant, conn=conn, now=w.now, initial=verified.get(row['initial_id']))
                self.assertIsNotNone(fact, (row['id'], row['kind']))
                for endpoint in (fact.previous, fact.current, fact.baseline):
                    raw = self.inputs[endpoint['publication']][fact.chart]
                    self.assertEqual(endpoint['record'], {field: raw[field] for field in CUMULATIVE})
                if w.fx.source == 'wahlap' and fact.kind == 'play':
                    source = self.inputs[fact.current['publication']][fact.chart]
                    self.assertEqual(iso(fact.occurred_at), source['update_datetime'])
                self.assertEqual(fact.current['record']['stage_cnt'], fact.previous['record']['stage_cnt'] + 1)
                verified[fact.id] = fact
        return list(verified.values())

    def ask(self, command='makina', *, replay=False):
        """A retry has the same event id. A fresh click always gets its own transport receipt."""
        w, seen = self.w, []
        commit = w.fx.publication['commitId']
        if commit not in self.inputs:
            self.inputs[commit] = {row_chart_id(row): row.copy() for row in w.fx.current['songs']}
        if not replay:
            self.serial += 1
        w.now += 15
        event = SimpleNamespace(group_id='synthetic-room', id=str(self.serial))
        key = visits.platform_key(event, w.fx.actor, command)
        self.assertTrue(key)
        receipt = 'SELECT delivered_at FROM makina_visit WHERE player=? AND request_key=?'

        async def receive(reply, check):
            check()
            self.assertFalse(self.rows(receipt, w.fx.player, key))
            seen.append(reply)

        self.assertTrue(asyncio.run(handle_text(
            w.fx.actor, command, w.fx.reader, w.engine, None, send_rendered=receive, clock=lambda: w.now,
            request_key=key, conversation=visits.conversation_key(event, w.fx.actor))))
        stamps = self.rows(receipt, w.fx.player, key)
        if replay:
            self.assertFalse(seen)
            self.assertEqual(len(stamps), 1)
            self.assertLess(stamps[0][0], w.now)
            return
        self.assertEqual(stamps, [(w.now,)], command)
        reply, = seen
        return reply

    def tap(self, reply, button):
        links = [command for label, command in reply.controls if label == button]
        self.assertEqual(len(links), 1, reply.controls)
        return self.ask(links[0])

    def test_a_hiroba_unbound_to_first_anniversary_without_a_sheet(self):
        self.hiroba_journey(START, split=True)

    def test_a_hiroba_captures_inside_one_month_include_the_full_score_gain(self):
        self.hiroba_journey(START + WEEK, split=False)

    def hiroba_journey(self, start, *, split):
        week = ANCHOR if split else ANCHOR + WEEK
        self.w = w = Room(self.root, source='hiroba', empty=True, delivered=False)
        w.now = start
        w.rows.append(dict(song_no=1, level=4, stage_cnt=8, high_score=720000, best_score_rank=4,
                           clear_cnt=1, full_combo_cnt=0, dondaful_combo_cnt=0,
                           crown='silver', update_datetime=iso(start - 90 * DAY)))
        w.publish(w.now - 60)
        records, w.fx.state.records = w.fx.state.records, []
        with self.assertRaises(NativeReadError):
            self.ask()
        w.fx.state.records = records
        home = self.ask()
        self.assertEqual(home.screen.companion.update, '更新hiroba')
        self.assertEqual(dict(home.controls)['更新并结算'], 'makina 更新并结算')
        self.balance(plays=0, exp=0, sand=0, bond=0, rewards=0, visits=1)
        anchor, = self.rows("SELECT value FROM makina_setting WHERE name LIKE 'practice.anchor.%'")
        self.assertEqual(json.loads(anchor[0])['first'], w.fx.publication['commitId'])

        w.practice(1)
        self.ask('makina 结算')
        self.ask('makina 结算', replay=True)
        self.balance(slots=1, growth=8, exp=5, sand=5, plays=1, memories=1)
        added = self.tap(self.ask('makina 自主练习'), '加入第 1 首')
        self.assertIn('加入清单后还没有新成绩', added.text)
        w.practice(1, high_score=741100)
        self.ask('makina 结算')
        self.assertIn('说不准是加入前还是加入后', self.ask('makina 清单').text)
        w.now = start + 8 * DAY
        self.assertIn('多了 21,100 分', self.ask('makina 回信').text)
        self.balance(bond=1, slots=0, plays=2)
        # These two endpoints straddle Monday, but BOTH are later than the checklist click.
        w.practice(1, high_score=793400)
        self.assertIn('练习周无法确定', self.ask('makina 结算').text)
        self.balance(slots=0, growth=0, exp=5, sand=5, plays=3, memories=3)
        self.assertIn('最佳多了 52,300 分', self.ask('makina 清单').text)
        previous = self.ask('makina 回信')
        self.assertIn('多了 21,100 分', previous.text)
        self.assertNotIn('793,400', previous.text)
        self.ask('makina 延续清单')
        self.balance(checklist=0)

        w.practice(1, high_score=811100, best_score_rank=5, full_combo_cnt=1, crown='gold')
        self.ask('makina 结算')
        self.balance(slots=1, exp=15, sand=15, plays=4, memories=4)
        self.assertIn('至少 2 周有记录', self.ask('makina 共同经历').text)
        self.assertIn('获得全连皇冠', self.ask('makina 个人回忆').text)
        # A capture spanning the new year cannot locate its 52,300-point gain
        # in either month. The two surrounding sessions can each be dated.
        months = ((32, '月报', '多了 21,100 分'), (35, '月报', '多了 17,700 分')) if split else (
            (32, '月报', '多了 91,100 分'),)
        for day, command, line in (*months, (90, '季度 1', '另有 1 条只能确认大致时间'),
                                   (366, '周年', '2 周留下了练习记录，一共 4 条')):
            w.now = start + day * DAY
            w.engine = GrowthEngine(w.path)
            page = self.ask('makina ' + command).text
            self.assertIn(line, page)
            if split and command == '月报':
                self.assertNotIn('多了 52,300 分', page)
                self.assertNotIn('多了 91,100 分', page)
        self.balance(exp=15, sand=15, bond=3, targets=0)
        for table in ('practice_target_exposure', 'practice_delivery_sync', 'practice_observation'):
            self.assertFalse(self.rows('SELECT 1 FROM ' + table))
        self.assertFalse(self.rows("SELECT 1 FROM reward WHERE kind='GoalReward'"))
        self.assertEqual(self.review('month')['frequent'], [['song:1:course:4', 2 if split else 4]])
        for kind in ('season', 'year'):
            review = self.review(kind)
            self.assertEqual((review['records'], review['loose'], review['goals'], review['golds']), (4, 1, 0, 0))
        facts = self.read_facts()
        self.assertEqual(Counter(f.kind for f in facts),
                         {'play': 4, 'growth-pb': 3, 'growth-flag': 1, 'growth-crown': 1})
        self.assertTrue(all(f.occurred_at is None and f.interval_start < f.interval_end and f.target_id is None
                            and f.spec['action'] is None for f in facts))
        self.assertEqual([f.reward_week for f in facts if f.kind == 'play'], [week, week, None, week + WEEK])

    def test_b_same_chart_before_delivery_then_pass_gold_and_continue_from_both_letter_buttons(self):
        self.w = w = Studio(self.root, '右手')
        self.ask()
        w.play((2,))
        self.ask('makina 结算')
        original = self.ask('makina 自主练习')
        self.tap(original, '加入第 1 首')
        self.balance(slots=1, targets=0, checklist=1)
        (place, initial_target), = self.rows('SELECT position,target_id FROM practice_checklist')
        self.assertIsNone(initial_target)
        baseline = w.fx.publication['commitId']
        w.sheet()
        targets = self.ask('makina 适用目标')
        self.assertIn('还差 410 分', targets.text)
        self.tap(targets, '加入第 1 首')
        # The old self-selected button must not replace the explicitly chosen goal.
        self.tap(original, '加入第 1 首')
        (chart, target, role, position), = self.rows('SELECT chart,target_id,role,position FROM practice_checklist')
        self.assertEqual((chart, role, position), ('song:2:course:4', 'continue', place))
        self.assertIsNotNone(target)
        w.play((13,), score=834000)
        self.ask('makina 结算')
        self.balance(slots=2, growth=16, exp=5, sand=5)
        w.play((2,), score=900000)
        self.ask('makina 结算')
        self.balance(slots=2, exp=11, sand=11)
        self.assertIn('离金合格线还差 40,000 分', self.ask('makina 清单').text)
        w.play((2,))
        self.ask('makina 结算')
        self.balance(slots=2, exp=11, sand=11)
        w.play((2,), score=940000)
        self.ask('makina 结算')
        self.ask('makina 结算', replay=True)
        self.ask('makina 结算')
        self.balance(slots=2, growth=16, exp=15, sand=15, plays=5)
        self.assertIn('拿到金合格，最佳多了 40,410 分', self.ask('makina 清单').text)
        self.assertEqual(self.rows("SELECT exp,sand FROM reward WHERE kind='GoalReward' ORDER BY id"),
                         [(6, 6), (4, 4)])
        ordinary, gold = [f for f in self.read_facts() if f.kind in ('goal', 'gold')]
        self.assertEqual((ordinary.target_id, ordinary.gold, gold.target_id, gold.gold),
                         (target, False, target, True))
        self.assertEqual(ordinary.baseline['publication'], baseline)
        self.assertEqual(ordinary.current['record']['high_score'], 900000)
        self.assertEqual(gold.current['record']['high_score'], 940000)
        self.ask('makina 延续清单')
        self.balance(checklist=0)

        w.day(8)
        letter = self.ask('makina 回信')
        self.assertIn('达成了 1 个目标，拿到 1 个金合格', letter.text)
        first = self.review('week')
        self.tap(letter, '加入第 1 首')
        self.tap(letter, '加入第 2 首')
        self.assertEqual(self.rows('SELECT chart,role FROM practice_checklist ORDER BY position'),
                         [('song:10:course:4', 'challenge'), ('song:13:course:4', 'free')])
        self.assertEqual(self.ask('makina 清单').text.count('加入清单后还没有新成绩'), 2)
        w.play((10,), score=900000)
        self.ask('makina 结算')
        self.ask('makina 延续清单')
        self.assertEqual(self.rows('SELECT chart FROM practice_checklist'), [('song:13:course:4',)])
        w.play((13,))
        self.ask('makina 清单')
        self.ask('makina 延续清单')
        self.balance(slots=2, growth=16, exp=37, sand=37, plays=7, checklist=0)
        self.assertIn('后来已经达成', self.ask('makina 回信').text)
        # A button on a previously received letter still names the original target. Once gold is
        # earned it must not start a second attempt, change that letter's original figures or pay.
        w.play((10,), score=940000)
        self.ask('makina 结算')
        self.assertIn('已经拿到金合格', self.tap(letter, '加入第 1 首').text)
        self.assertIn('后来已经达成', self.ask('makina 回信').text)
        self.balance(slots=2, growth=16, exp=45, sand=45, plays=8, checklist=0)
        self.assertEqual(self.review('week'), first)
        self.assertEqual([f.kind for f in self.read_facts() if f.kind in ('goal', 'gold')],
                         ['goal', 'gold', 'goal', 'gold'])

    def test_c_six_weeks_of_attempts_with_no_change_to_best(self):
        self.w = w = Studio(self.root, '切分音')
        self.ask()
        w.sheet()
        for week in range(6):
            if week:
                w.day(week * 7)
            w.play((10,))
            self.ask('makina 结算')
            self.balance(growth=8, slots=1, plays=week + 1)
        home = self.ask()
        self.assertIn('风，走过立交桥', home.text)
        pages = [self.ask('makina 适用目标')]
        followed = set()
        while next_page := dict(pages[-1].controls).get('下一页'):
            self.assertNotIn(next_page, followed)
            followed.add(next_page)
            pages.append(self.ask(next_page))
        self.assertNotIn('青空快车', pages[0].text)
        self.assertIn('青空快车', pages[-1].text)
        self.assertIn('最近没有新的突破，换一首也好', pages[-1].text)
        self.assertIn('青空快车', self.ask('makina 共同经历').text)
        self.assertIn('常来的老地方', self.ask('makina 个人回忆').text)
        w.day(43)
        self.assertIn('青空快车', self.ask('makina 回信').text)
        self.assertIn('达成目标 0 个 · 金合格 0 个', self.ask('makina 月报').text)
        self.balance(exp=55, sand=55, bond=6)
        self.assertFalse(self.rows("SELECT 1 FROM reward WHERE kind='GoalReward'"))
        self.assertFalse(self.review('month')['changes'])
        self.assertEqual(self.rows("SELECT kind FROM personal_memory WHERE chart<>'' ORDER BY number"),
                         [('first',), ('song',)])
        facts = self.read_facts()
        self.assertEqual([f.kind for f in facts], ['play'] * 6)
        self.assertTrue(all(f.current['record']['high_score'] == 898800 for f in facts))

    def test_e_over_cap_memory_to_archived_purchase_and_anonymous_anniversary(self):
        self.w = w = Studio(self.root, '隐私昵称')
        self.ask()
        for week in range(4):
            if week:
                w.day(week * 7)
            w.play(range(1, 13))
            self.ask('makina 结算')
        self.balance(exp=435, sand=355, plays=48, growth=100, slots=12)
        w.play((13,), score=924500, combo=True)
        self.ask('makina 结算')
        self.balance(exp=435, sand=355, plays=49, growth=100, slots=12)
        album = self.ask('makina 个人回忆')
        card = self.ask(next(cmd for _, cmd in album.controls if cmd.startswith('makina 回忆卡 ')))
        self.assertIn('逆风纸飞机', card.text)
        saved = self.tap(card, '收藏')
        self.balance(favorites=1)
        self.tap(saved, '移出收藏')
        self.balance(favorites=0)
        self.assertEqual(self.rows("SELECT kind FROM personal_memory WHERE chart='song:13:course:4'"), [('combo',)])
        w.day(29)
        self.tap(self.ask('makina 回信'), '加入第 1 首')
        self.assertIn('逆风纸飞机', self.ask('makina 清单').text)
        gifts = self.ask('makina 成长礼物')
        self.assertIn('薄荷练习本', gifts.text)
        self.assertEqual(self.rows("SELECT item_id,source_reference FROM inventory_entitlement "
                                   "WHERE source_reference LIKE 'level/%' ORDER BY acquired_at"),
                         [('gift_palette_mint', 'level/3'), ('gift_frame_first', 'level/5')])
        w.day(90)
        self.assertIn('练习记录 49 条', self.ask('makina 季度 1').text)
        archive = self.ask('makina 主题 1')
        self.assertIn('档案商店常驻', archive.text)
        trial = self.tap(archive, '暖雪围巾')
        wish = self.tap(trial, '设为收藏目标')
        self.assertIn('还差 545 星砂', wish.text)
        goal = "SELECT value FROM makina_setting WHERE name='collection_goal'"
        self.assertEqual(self.rows(goal), [('304',)])
        self.tap(wish, '取消目标')
        self.assertFalse(self.rows(goal))
        price = self.tap(self.tap(archive, '初雪蓝'), '核对价格')
        self.balance(sand=355, purchases=0)
        bought = self.tap(price, '确认兑换')
        self.ask(dict(price.controls)['确认兑换'], replay=True)
        self.tap(price, '确认兑换')
        self.balance(sand=175, purchases=1)
        self.assertEqual(self.rows('SELECT item_id,price FROM purchase'), [('winter_palette', 180)])
        self.tap(bought, '换上')
        self.assertEqual(self.rows('SELECT item_id FROM equipped_item'), [('winter_palette',)])
        self.tap(self.tap(self.ask('makina 衣橱'), '配色'), '卸下配色')
        self.assertFalse(self.rows('SELECT 1 FROM equipped_item'))

        w.day(366)
        w.engine = GrowthEngine(w.path)
        year = self.ask('makina 周年')
        self.assertIn('一共 49 条，走过 13 张谱面', year.text)
        preview = self.tap(year, '分享周年卡')
        self.tap(preview, '取消分享')
        self.assertIsNone(self.tap(preview, '确认分享').card)
        shares = "SELECT occurred_at FROM growth_memory WHERE kind='share'"
        self.assertFalse(self.rows(shares))
        new = self.tap(year, '分享周年卡')
        sent = self.tap(new, '确认分享')
        self.assertIsNotNone(sent.card)
        self.assertEqual(sent.screen.feature.card, new.screen.feature.card)
        self.assertEqual(self.rows(shares), [(w.now,)])
        for reply in (preview, new, sent):
            self.assertEqual(reply.player, '')
            for private in (w.alias, w.fx.player, w.fx.actor, 'synthetic-room', '第一次翻开这里'):
                self.assertNotIn(private, repr((reply.text, reply.screen.feature.card)))
        self.balance(sand=175, purchases=1, bond=13, targets=0, favorites=0, checklist=1)
        (source, purchase_id), = self.rows('SELECT i.source_reference,p.id FROM inventory_entitlement i '
                                           'JOIN purchase p ON i.player=p.player AND i.item_id=p.item_id')
        self.assertEqual(source, f'purchase/{purchase_id}')
        self.assertEqual(sum(f.kind == 'play' for f in self.read_facts()), 49)
