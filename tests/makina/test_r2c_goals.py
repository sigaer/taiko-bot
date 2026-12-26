"""Counterexamples for the R2 candidate. Use the actual authorized sheet and settlement when selecting."""
from dataclasses import replace
from itertools import product
import json
import os
import tempfile
import unittest

from experience_r2 import DAY, Room, iso
from test_native import action
import test_r2b_goals as cases
from test_r2b_goals import GOLD, bonus, crown, observation, score, spec, specialist
from taiko_bot.makina import checklist, goal_shortlist as shortlist, goal_suggestions as suggestions
from taiko_bot.makina.display_catalog import load_catalog
from taiko_bot.makina.reward_weeks import WEEK
from taiko_bot.portfolio.batch import _prediction_expiry


def chart(song):
    return f'song:{song}:course:4'


class Boundaries(unittest.TestCase):
    def test_same_gap_at_different_scores_and_near_a_million(self):
        for ready, fresh, current, gap in product(
                (None, 'ready_now', 'reasonable_stretch', 'unrecognized'), (False, True),
                (500000, 820000, 899590, 900000, 960000, 990000, 999000, 999999),
                (1, 410, 1000, 2500, 4000, 5000, 10000, 20000, 40000, 40001, 80000)):
            if current + gap > 1000000:
                continue
            step = spec(score(3, current + gap, ready=ready))
            result = shortlist.reach(step, observation(current), gold=False, fresh=fresh)
            if gap > 40000 or current + gap == 1000000:
                self.assertIn(result, (shortlist.LONG, shortlist.FAR), (ready, fresh, current, gap))
            if result == shortlist.CLOSE:
                self.assertLessEqual(gap, 5000)
                self.assertLessEqual(2 * gap, 1000000 - current)
                if not fresh or ready not in ('ready_now', 'reasonable_stretch'):
                    self.assertLessEqual(4 * gap, 1000000 - current)
            if result in (shortlist.READY, shortlist.STRETCH, shortlist.LONG):
                self.assertTrue(fresh and ready in ('ready_now', 'reasonable_stretch'))

    def test_no_made_up_prediction_from_an_old_unzoned_or_different_catalogue_card(self):
        card = score(3, ready='ready_now')
        self.assertIsNone(_prediction_expiry(card))
        for invalid in ('bad', '2027-01-04', '2027-01-04T03:00:00', None, []):
            card['evidence']['details']['b4ValidUntil'] = invalid
            self.assertIsNone(_prediction_expiry(card))
        now = 1_800_000_000
        card['evidence']['details'] = dict(b4ValidUntil=iso(now + WEEK), evidenceValidUntil=iso(now + DAY))
        self.assertEqual(_prediction_expiry(card), now + DAY)
        original = dict(action={'catalogRevision': 'a'}, predictionUntil=now + 60 * DAY)
        for elapsed, catalog, expected in ((-1, 'a', False), (0, 'a', True), (DAY, 'b', False),
                                            (DAY, None, False), (30 * DAY, 'a', True), (30 * DAY + 1, 'a', False)):
            self.assertIs(shortlist.fresh_prediction(original, now, now + elapsed, catalog), expected)

    def test_rare_clears_on_difficult_charts_are_never_an_easy_next_goal(self):
        for ready, stars, total, successes in product((None, 'ready_now', 'reasonable_stretch'), (9, 10),
                                                       (12, 30, 100), (0, 1, 2)):
            item = observation(899999)
            item['record'].update(stage_cnt=total, clear_cnt=successes)
            for card in (score(3, ready=ready), crown(3, ready=ready)):
                result = shortlist.reach(spec(dict(card, stars=stars)), item, gold=False)
                self.assertIn(result, (shortlist.LONG, shortlist.FAR))
            self.assertEqual(shortlist.reach(spec(dict(specialist(3), stars=stars)), item, gold=False), shortlist.OPEN)


class GoalFlows(unittest.IsolatedAsyncioTestCase):
    room = cases.SelectionTests.room
    read = cases.SelectionTests.read
    songs = staticmethod(cases.SelectionTests.songs)

    def ordinary_room(self, **options):
        temp = tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR'])
        self.addCleanup(temp.cleanup)
        return Room(temp.name, **options)

    async def test_none_ready_and_stretch_are_all_manual_only_at_eighty_thousand(self):
        for ready in (None, 'ready_now', 'reasonable_stretch'):
            cards = [score(3, ready=ready)]
            if ready == 'reasonable_stretch':
                cards.append(score(4, ready='ready_now'))  # the real owner balances stretch with ready cards
            w = self.room(cards, {3: 820000})
            for command in ('makina', 'makina 结算', 'makina 聊聊 热身'):
                self.assertFalse((await w.reply(command)).screen.companion.options, (ready, command))
            offered = self.read(w, extras=GOLD)
            self.assertIn(3, self.songs(offered))
            self.assertEqual({item.reach for item in offered}, {shortlist.LONG if ready else shortlist.FAR})
            self.assertTrue(all(not item.daily for item in offered))
            self.assertEqual(self.read(w, suggestions.session), suggestions.Session())
            self.assertNotIn('合成曲', (await w.reply('makina 清单')).text)
            explicit = await w.reply('makina 适用目标')
            self.assertIn('长期挑战', explicit.text)
            command = next(cmd for label, cmd in explicit.controls if label == '加入第 1 首')
            self.assertIn('加好了', (await w.reply(command)).text)
            with w.engine.ledger.snapshot() as conn:
                entry, = checklist.entries(conn, w.fx.player)
                self.assertEqual((entry['target_id'], entry['role']), (offered[0].number, 'challenge'))
                self.assertEqual(conn.execute('SELECT COUNT(*) FROM reward').fetchone()[0], 0)
            self.assertFalse((await w.reply('makina')).screen.companion.options)
            w.practice(3, high_score=825000)
            await w.reply('makina 结算')
            self.assertIn('长期挑战 · 比起点高了 5,000 分', (await w.reply('makina 适用目标')).text)
            w.now += WEEK
            letter = await w.reply('makina 回信')
            self.assertFalse(any('加入清单 目标' in cmd for _, cmd in letter.controls))

    async def test_410_before_40000_with_two_real_gold_and_both_extras_open(self):
        w = self.ordinary_room(score=899590)
        await w.two_gold()
        w.practice(12, high_score=900000)
        for command in ('makina 结算', 'makina', 'makina 适用目标'):
            result = await w.reply(command)
            self.assertIn('金色三重奏 2/3', result.text)
            self.assertIn('三档齐鸣 2/3', result.text)
            first = result.screen.companion.options[0]
            self.assertEqual(first.chart.name, '合成曲 10')
            self.assertIn('还差 410 分', first.ordinary)
            self.assertIn('还差 40,410 分', first.gold)
            self.assertIn('金合格还远', first.focus)
        a, b = self.read(w, extras=GOLD)[:2]
        self.assertEqual((a.ordinary_gap, a.gold_gap, b.passed, b.gold_gap), (410, 40410, True, 40000))
        self.assertEqual((a.bonus, b.bonus), (0, 2))
        # Search both orderings, every possible combined bonus weight, attention and preference.
        checked = 0
        for far, points, preferred, prior, swap, gold, age in product(
                (40000, 30000, 20000, 10000), range(4), ('轻松', '均衡', '挑战'),
                (None, w.now - DAY), (True, False), (True, False), (0, 20 * DAY)):
            distant = replace(b, bonus=points, aim=far, passed=gold, started=w.now - age)
            eligible = (a, distant) if swap else (distant, a)
            chosen = suggestions._order(eligible, w.now, prior=prior, preferences=('成绩', preferred))
            self.assertEqual(chosen[0], a)
            checked += 1
        self.assertEqual(checked, 768)

    async def test_moderate_ordinary_gap_cannot_hide_a_remote_gold_line(self):
        w = self.room([score(3)], {3: 890600})
        result = await w.reply('makina 适用目标')
        first = result.screen.companion.options[0]
        self.assertIn('还差 9,400 分', first.ordinary)
        self.assertIn('金合格还远', first.focus)

    async def test_preferences_guide_comparable_options_only(self):
        w = self.room([specialist(3), crown(5)], {})
        for focus, song in (('专项', 3), ('皇冠', 5)):
            await w.reply('makina 方向 ' + focus)
            self.assertEqual(self.songs(self.read(w, single=True)), [song])
        w = self.room([specialist(3), crown(5), score(7)], {7: 899590})
        for focus in ('专项', '皇冠', '探索', '均衡'):
            await w.reply('makina 方向 ' + focus)
            self.assertEqual(self.songs(self.read(w, single=True)), [7])

    async def test_a_pass_with_40000_left_is_never_a_warm_up_or_carry(self):
        w = self.room([score(3, ready='ready_now')], {3: 899000})
        await w.reply('makina')
        w.practice(3, high_score=900000)
        await w.reply('makina 结算')
        only, = self.read(w, extras=GOLD)
        self.assertEqual((only.aim, only.passed), (40000, True))
        session = self.read(w, suggestions.session)
        self.assertIsNone(session.warmup)
        self.assertIsNone(session.carry)
        self.assertFalse((await w.reply('makina 聊聊 热身')).screen.companion.options)

    async def test_a_repeated_gold_chart_can_be_close_but_cannot_be_the_third(self):
        w = self.ordinary_room()
        await w.two_gold()
        w.fx.offer([dict(action(2), actionId='again', target=946000,
                         lifecycle=dict(field='high_score', threshold=946000))])
        w.deliver()
        result = await w.reply('makina 适用目标')
        first = result.screen.companion.options[0]
        self.assertEqual((first.chart.name, first.benefit), ('合成曲 2', ''))
        self.assertIn('金色三重奏 2/3', result.text)
        w.practice(2, high_score=980000)
        paid = await w.reply('makina 结算')
        self.assertIn('金色三重奏 2/3', paid.text)
        self.assertNotIn('已获得 +15', paid.text)
        self.assertEqual(paid.screen.opportunities_used, 2)

    async def test_the_original_distant_warmup_is_excluded_on_every_surface(self):
        w = self.ordinary_room()
        await w.reply('makina')
        with w.fx.reader.grant(w.fx.actor) as grant, w.engine.ledger.snapshot() as conn:
            catalog = load_catalog(grant._songs, grant.catalog_revision, grant.source)
            for easy in (2, 12):
                stars = {key: replace(row, stars=4 if key == chart(easy) else 6 if key == chart(10) else 9)
                         for key, row in catalog.items()}
                session = checklist.ideas(conn, grant, w.now, stars)
                self.assertFalse({chart(2), chart(12)} & {item.chart for item in session.values()})
        for command in ('makina 聊聊 热身', 'makina 清单'):
            text = (await w.reply(command)).text
            for song in (2, 12):
                self.assertNotIn(f'合成曲 {song} ·', text)

    async def test_original_deadline_does_not_renew_and_old_cards_do_not_get_an_estimate(self):
        w = self.room([score(3, ready='ready_now')], {3: 880000})
        await w.reply('makina')
        first, = self.read(w)
        self.assertEqual((first.reach, first.spec['predictionUntil']), (shortlist.READY, w.now + WEEK))
        self.assertNotIn('predictionUntil', first.spec['action'])
        w.now += WEEK + 1
        self.assertEqual(self.read(w)[0].reach, shortlist.OPEN)
        again = dict(score(3, ready='ready_now'), actionId='replacement')
        again['evidence']['details']['b4ValidUntil'] = iso(w.now + WEEK)
        w.publish(w.now - 5)
        w.fx.offer([again])
        w.deliver()
        await w.reply('makina')
        held, = self.read(w)
        self.assertEqual((held.number, held.reach, held.spec), (first.number, shortlist.OPEN, first.spec))
        with w.engine.ledger.snapshot() as conn:
            actions = [row[0] for row in conn.execute(
                'SELECT action FROM practice_target_exposure WHERE target=? ORDER BY delivery', (first.number,))]
            self.assertEqual(actions, ['a3', 'replacement'])
        old = self.ordinary_room()
        await old.reply('makina')
        old_card = next(item for item in self.read(old) if item.chart == chart(2))
        self.assertNotIn('predictionUntil', old_card.spec)
        self.assertEqual(old_card.reach, shortlist.FAR)

    async def test_only_crowns_only_training_and_cold_start(self):
        for cards, lane in (([crown(3)], 'full_combo'), ([specialist(3)], 'specialist'),
                            ([specialist(19)], 'new')):
            w = self.room(cards, {})
            await w.reply('makina')
            item, = self.read(w, single=True)
            self.assertEqual(item.lane, lane)
            self.assertIsNone(item.aim)
            self.assertFalse(item.near)
        w = self.room([crown(3, 'dondaful_combo', ready='ready_now')], {})
        self.assertFalse((await w.reply('makina')).screen.companion.options)
        self.assertIn('长期挑战', (await w.reply('makina 适用目标')).text)

    async def test_five_tries_without_progress_also_pause_after_an_early_pb(self):
        w = self.room([score(3, ready='ready_now')], {3: 899000})
        await w.reply('makina')
        w.practice(3, high_score=899100)
        await w.reply('makina 结算')
        for attempt in range(suggestions.REST_TRIES):
            w.practice(3)
            result = await w.reply('makina 结算')
            self.assertEqual(bool(result.screen.companion.options), attempt + 1 < suggestions.REST_TRIES)
        self.assertEqual(self.read(w, extras=GOLD, single=True).reason, 'rest')
        self.assertEqual(self.read(w, suggestions.session), suggestions.Session())
        self.assertIn('换一首', (await w.reply('makina 适用目标')).text)
        w.practice(3, high_score=899900)
        self.assertIn('还差 100 分', (await w.reply('makina 结算')).text)

    async def test_two_real_lines_on_one_chart_take_one_position_and_keep_both_baselines(self):
        w = self.room([score(3, target=900000)], {3: 899590})
        await w.reply('makina')
        w.now += 60
        w.publish(w.now - 5)
        w.fx.offer([dict(score(3, target=960000), actionId='another')])
        w.deliver()
        await w.reply('makina')
        for extras in (GOLD, bonus('x', 'y', levels=('daily', 'stretch'))):
            only, = self.read(w, extras=extras)
            self.assertEqual((only.ordinary_gap, only.near), (410, True))
        with w.engine.ledger.snapshot() as conn:
            targets = [json.loads(row[0])['action']['target'] for row in conn.execute(
                "SELECT spec FROM practice_target WHERE baseline IS NOT NULL AND json_extract(spec,'$.category')='score_growth'")]
            self.assertEqual(sorted(targets), [900000, 960000])
