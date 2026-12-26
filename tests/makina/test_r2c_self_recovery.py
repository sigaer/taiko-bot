"""Self-selected practice and its shared rules when one chart also has an issued goal."""
import asyncio
from contextlib import ExitStack
import json
import unittest
from unittest.mock import patch

from experience import iso
from experience_r2 import Room
from test_r2b_goals import specialist
from test_r2c_final_parity import interrupted_history
import test_r2c_practice as practice
import test_r2c_progress_audit as audit
from taiko_bot.makina import chapter_evidence, practice_revision, weekly_budget, weekly_tiers
from taiko_bot.makina.native import NativeGrant
from taiko_bot.makina.release_calendar import ANCHOR, WEEK


CHART = 'song:1:course:4'
THIRD = ANCHOR + 2 * WEEK
REFINED = [(False, 'fc'), (True, 'fc'), (True, 'existing'), (True, 'perfect'), (True, 'two_fc')]


class SelfRecovery(unittest.TestCase):
    setup = staticmethod(practice.Practice.setup_world)
    hide = staticmethod(interrupted_history)

    def opened(self, source, rows):
        c = practice.Practice()
        self.addCleanup(c.doCleanups)
        self.setup(c, rows=rows, source=source)
        c.ask()
        self.assertEqual(c.sql('SELECT COUNT(*) FROM practice_event'), [(0,)])
        return c

    @staticmethod
    def play(c, score, seconds=300, *, exact=True, **changes):
        if c.w.fx.source == 'wahlap':
            changes['highscore_datetime'] = iso(c.w.now + seconds - 15) if exact else None
            rank = {910000: 5, 960000: 7, 1000000: 8}[score]
        else:
            # The synthetic Hiroba publisher has verified badge names for ranks 4 and 5.
            rank = 4 if score == 910000 else 5
        c.sync(1, seconds=seconds, high_score=score, best_score_rank=rank, **changes)

    def restored(self, source, exact, order, *, mixed=False, others=()):
        c = self.opened(source, 15 if not mixed else 2)
        self.play(c, 960000)
        self.play(c, 910000, WEEK)
        with ExitStack() as earlier, ExitStack() as later:
            if order != 'continuous':
                earlier.enter_context(self.hide(c.w))
            c.ask()
            # One independent observation after the Monday boundary. It
            # cannot be a play, but it can narrow a future Hiroba interval.
            c.sync(seconds=WEEK)
            c.ask()
            if mixed:
                c.sync(2, high_score=950000)
            self.play(c, 1000000, exact=exact, full_combo_cnt=1, dondaful_combo_cnt=1, crown='dondaful')
            if order not in ('continuous', 'single'):
                later.enter_context(self.hide(c.w))
            c.ask()
            if others:
                c.sync(*others)
                c.ask()
            if order in ('earlier', 'later'):
                (earlier if order == 'earlier' else later).close()
                c.sync()
                c.ask()
            old = c.sql('SELECT * FROM reward')
            numbers = c.sql('SELECT number FROM personal_memory')
        c.sync()
        c.ask()
        self.assertLessEqual(set(old), set(c.sql('SELECT * FROM reward')))
        self.assertLessEqual(set(numbers), set(c.sql('SELECT number FROM personal_memory')))
        self.assertFalse(c.sql('SELECT id FROM practice_target'))
        self.assertFalse(c.sql("SELECT id FROM reward WHERE kind='GoalReward'"))
        self.assertFalse(c.sql("SELECT id FROM practice_event WHERE target_id IS NOT NULL"))
        return c

    def stable(self, c):
        def snapshot():
            return (c.sql('SELECT * FROM practice_event ORDER BY id'),
                    c.sql('SELECT * FROM reward ORDER BY id'),
                    c.sql('SELECT * FROM weekly_reward_opportunity ORDER BY week,chart'),
                    c.sql('SELECT * FROM personal_memory ORDER BY number'))

        before = snapshot()
        c.ask()
        c.sync()
        c.ask()
        self.assertEqual(snapshot(), before)
        self.assertEqual(c.sql('SELECT exp,sand,bond FROM profile'),
                         c.sql('SELECT SUM(exp),SUM(sand),SUM(bond) FROM reward'))
        return audit.ProgressAudit.assert_history(c)

    def compare(self, source, exact, order):
        c = self.restored(source, exact, order, mixed=True)
        expected = [(CHART, 820000, 960000, 140000, None), ('song:2:course:4', 820000, 950000, 130000, None)]
        if exact:
            expected.append((CHART, 960000, 1000000, 40000, 'dondaful_combo'))
        self.assertCountEqual([(e.chart, e.pb_before, e.pb_after, e.pb_delta, e.crown) for e in c.experiences()],
                              expected)
        cards = [(chart, json.loads(raw)) for chart, raw in c.sql('SELECT chart,detail FROM personal_memory')]
        self.assertCountEqual([(key, d['before'], d['after'], d['delta']) for key, d in cards if 'delta' in d],
                              [item[:4] for item in expected])
        self.assertEqual(c.count("kind='growth-crown' AND " + practice_revision.current('practice_event')), int(exact))
        with c.w.fx.reader.grant(c.w.fx.actor) as grant, c.w.engine.ledger.snapshot() as db:
            chapter = chapter_evidence.summarize(db, grant, THIRD, THIRD + WEEK, c.w.now, breakthroughs=3)
        self.assertEqual((chapter['records'], chapter['bests'], chapter['goals'], chapter['golds']),
                         (1 + int(exact), 1 + int(exact), 0, 0))
        self.assertCountEqual([(b['chart'], b['before'], b['after']) for b in chapter['breakthroughs']],
                              [item[:3] for item in expected[1:]])
        if exact:
            row, = c.sql("SELECT detail FROM practice_event e WHERE chart=? AND kind='growth-pb' "
                         "AND reward_week=? AND " + practice_revision.current(), CHART, THIRD)
            original = json.loads(row[0])['previous_observation']
            self.assertEqual(original['record']['high_score'], 910000)
            self.assertEqual(original['counterFloor']['high_score'], 960000)
        self.assertEqual(self.stable(c)['practice'], len(expected))

    def test_exact_pb_is_measured_against_the_previous_high_even_when_the_first_page_returns_last(self):
        for source, exact in (('wahlap', True), ('wahlap', False), ('hiroba', False)):
            for order in ('continuous', 'single', 'both', 'earlier', 'later'):
                with self.subTest(source=source, exact=exact, order=order):
                    self.compare(source, exact, order)

    def test_first_play_for_the_slot_is_independent_of_when_this_weeks_history_arrived(self):
        for source, exact in (('wahlap', True), ('wahlap', False), ('hiroba', False)):
            for interrupted in (False, True):
                with self.subTest(source=source, exact=exact, interrupted=interrupted):
                    self.same_week(source, exact, interrupted)

    def same_week(self, source, exact, interrupted):
        c = practice.Practice()
        self.addCleanup(c.doCleanups)
        self.setup(c, source=source, rows=1)
        w = c.w
        # The second chart must start genuinely unplayed. Replacing
        # an earlier eight-play row by a zero would be a counter reset.
        w.rows.append(dict(w.rows[0], song_no=2, stage_cnt=0, high_score=0, clear_cnt=0, crown='none',
                           best_score_rank=0))
        c.sync()
        c.ask()
        self.play(c, 960000)
        self.play(c, 910000)
        with self.unavailable(w, interrupted):
            c.ask()
            c.sync()
            c.ask()
            self.play(c, 1000000, exact=exact, full_combo_cnt=1, dondaful_combo_cnt=1, crown='dondaful')
            c.ask()
            slot = c.sql('SELECT * FROM weekly_reward_opportunity')
            self.assertEqual(len(slot), 1)
        c.sync()
        c.ask()
        self.assertEqual(c.sql('SELECT * FROM weekly_reward_opportunity'), slot)
        # The ninth play is the first of this week. The eleventh can
        # add a crown to all directions, never reprice the first play.
        with w.engine.ledger.snapshot() as db:
            rules = json.loads(db.execute('SELECT rules FROM cycle WHERE week=?', (ANCHOR,)).fetchone()[0])
            facts = weekly_budget.bond_week(db, w.fx.player, ANCHOR, rules)
        primary = {'replay', 'score_growth'}
        self.assertEqual((facts.charts, facts.credited), (1, primary))
        self.assertEqual(facts.directions, primary | ({'crown'} if exact else set()))
        if source == 'hiroba':
            # This fixture has no verified zero-play capture. The first
            # complete Hiroba observation is a baseline, not a debut.
            c.sync(2, high_score=860000, clear_cnt=1, crown='silver', best_score_rank=4)
            c.ask()
            self.assertEqual(c.sql('SELECT * FROM weekly_reward_opportunity'), slot)
            self.assertEqual(c.count("chart='song:2:course:4'"), 0)
            c.sync(2, high_score=960000, clear_cnt=2, full_combo_cnt=1, crown='gold', best_score_rank=5)
            weekly = eligible = primary | {'crown'}
        elif exact:
            c.sync(2, high_score=630000, clear_cnt=0, crown='none', best_score_rank=2)
            eligible = primary | {'discovery'}
            weekly = eligible | {'crown'}
        else:
            c.sync(2, high_score=960000, clear_cnt=1, full_combo_cnt=1, crown='gold', best_score_rank=5)
            weekly = eligible = primary | {'discovery', 'crown'}
        c.ask()
        with w.engine.ledger.snapshot() as db:
            facts = weekly_budget.bond_week(db, w.fx.player, ANCHOR, rules)
        self.assertEqual((facts.charts, facts.directions, facts.credited), (2, weekly, eligible))
        c.sync(seconds=WEEK + 2 * 86400)
        c.ask()
        self.assertFalse(c.sql('SELECT id FROM practice_target'))
        self.assertEqual(c.scalar('SELECT COUNT(slot) FROM weekly_reward_opportunity'), 2)
        self.assertEqual(c.sql('SELECT SUM(exp),SUM(sand),SUM(bond) FROM reward WHERE week=?', ANCHOR),
                         [(5, 5, 3 if len(eligible) == 4 else 2)])
        self.stable(c)

    def tiers(self, c, used, verified, growth, exp, sand):
        with c.w.engine.ledger.snapshot() as db:
            week = weekly_tiers.read(db, c.w.fx.player, THIRD)
        self.assertEqual((week.used, week.verified, week.growth), (used, verified, growth))
        self.assertEqual(week.credited_growth, 100 * used // 12)
        self.assertEqual(c.sql('SELECT COUNT(slot),SUM(growth) FROM weekly_reward_opportunity WHERE week=?', THIRD),
                         [(used, week.credited_growth)])
        self.assertEqual(c.sql('SELECT COALESCE(SUM(exp),0),COALESCE(SUM(sand),0) FROM reward '
                               'WHERE tier IS NOT NULL AND week=?', THIRD), [(exp, sand)])

    def fill(self, source, last):
        c = self.restored(source, False, 'single')
        self.tiers(c, 1, 0, 0, 0, 0)
        c.sync(2, 3)
        report = c.ask()
        self.assertIn('本周阶段进度 16/100', report)
        self.assertNotIn('基础成长 +17', report)
        history = c.ask('makina 本周练习记录')
        self.assertIn('已使用本周名额', history)
        self.assertNotIn('基础成长 +9', history)
        self.tiers(c, 3, 2, 16, 0, 0)
        c.sync(4)
        c.ask()
        self.tiers(c, 4, 3, 25, 10, 10)
        c.sync(*range(5, 13))
        c.ask()
        self.tiers(c, 12, 11, 91, 70, 55)
        for command in ('makina', 'makina 周计划', 'makina 结算'):
            reply = asyncio.run(Room.reply(c.w, command))
            self.assertIn('按 11 张有效谱面计算阶段进度', reply.text)
            self.assertEqual((reply.screen.week.growth, reply.screen.opportunities_used), (91, 12))
        # Both another chart beyond the paid slots and a real new play on
        # the corrected chart restore the twelfth distinct verified chart.
        c.sync(last)
        self.assertIn('本周阶段进度 100/100', c.ask())
        self.tiers(c, 12, 12, 100, 100, 80)
        self.assertEqual(c.sql('SELECT COUNT(*) FROM weekly_reward_opportunity WHERE week=?', THIRD),
                         [(12 if last == 1 else 13,)])
        self.assertNotIn('记录已更正', c.ask('makina 周计划'))
        c.sync(1, 13, 14)
        c.ask()
        self.tiers(c, 12, 12, 100, 100, 80)
        self.assertEqual(c.sql("SELECT COUNT(*) FROM reward WHERE week=? AND kind='PracticeReward'", THIRD), [(12,)])
        c.sync(seconds=WEEK + 86460)
        c.ask()
        self.assertEqual(c.sql('SELECT SUM(bond) FROM reward WHERE week=?', THIRD), [(3,)])
        self.stable(c)

    def test_a_disproved_early_play_cannot_advance_the_next_tier(self):
        for source in ('wahlap', 'hiroba'):
            for last in (1, 13):
                with self.subTest(source=source, last=last):
                    self.fill(source, last)

    def test_paid_tiers_survive_even_if_the_new_week_summary_has_only_eleven_charts(self):
        for source in ('wahlap', 'hiroba'):
            with self.subTest(source=source):
                self.preserve(source)

    def preserve(self, source):
        c = self.restored(source, False, 'single', others=range(2, 13))
        self.tiers(c, 12, 11, 91, 100, 80)
        old = c.sql('SELECT * FROM reward WHERE tier IS NOT NULL ORDER BY id')
        c.sync(13)
        self.assertIn('本周阶段进度 100/100', c.ask())
        self.tiers(c, 12, 12, 100, 100, 80)
        self.assertEqual(c.sql('SELECT * FROM reward WHERE tier IS NOT NULL ORDER BY id'), old)
        self.stable(c)

    def test_an_undone_pb_on_a_real_fc_cannot_add_an_extra_bond_direction(self):
        for mode in ('continuous', 'recovered', 'paid', 'replayed'):
            with self.subTest(mode=mode):
                self.directions(mode)

    def corrected(self, *, training=False, crown='fc', score=880000):
        c = self.opened('wahlap', 2)
        w = c.w
        # An earlier offer lets both endpoints witness attendance while
        # the intermediate source receipt is unavailable.
        w.fx.offer([(specialist if training else practice.action)(1)])
        w.deliver()
        c.ask()
        w.rows[0]['high_score'] = 880000
        if crown != 'fc':
            w.rows[0].update(full_combo_cnt=1, crown='gold')
        c.sync()  # corrected metadata, no play
        if crown in ('perfect', 'two_fc'):
            c.sync(1, high_score=score, clear_cnt=2, full_combo_cnt=2 if crown == 'two_fc' else 1,
                   dondaful_combo_cnt=1, crown='dondaful')
        else:
            c.sync(1, high_score=score, full_combo_cnt=1, crown='gold')
        c.sync()
        return c

    def unavailable(self, w, interrupted):
        missing = ExitStack()
        if interrupted:
            missing.enter_context(self.hide(w))
            missing.enter_context(patch.object(NativeGrant, 'evidence_series', return_value=None))
        return missing

    def directions(self, mode):
        c = self.corrected()
        w = c.w
        interrupted = mode != 'continuous'
        with self.unavailable(w, interrupted):
            c.ask()
            slot = c.sql('SELECT * FROM weekly_reward_opportunity')
            initial = json.loads(c.scalar('SELECT behaviors FROM weekly_reward_opportunity'))
            self.assertEqual('score_growth' in initial, interrupted)
            if mode == 'paid':
                c.sync(seconds=WEEK + 2 * 86400)
                c.ask()
                self.assertEqual(c.scalar('SELECT SUM(bond) FROM reward'), 2)
                paid = c.sql('SELECT * FROM reward WHERE bond>0')
        c.sync()
        c.ask()
        self.assertEqual(c.sql('SELECT * FROM weekly_reward_opportunity'), slot)
        self.assertFalse(c.sql("SELECT id FROM reward WHERE kind='GoalReward'"))
        self.assertEqual(c.count("kind='growth-pb' AND " + practice_revision.current('practice_event')), 0)
        if mode == 'replayed':
            c.sync(1, high_score=892000)
            c.ask()
        with w.engine.ledger.snapshot() as db:
            rules = json.loads(db.execute('SELECT rules FROM cycle WHERE week=?', (ANCHOR,)).fetchone()[0])
            facts = weekly_budget.bond_week(db, w.fx.player, ANCHOR, rules)
        self.assertEqual(facts.credited, {'replay', 'crown'})
        self.assertEqual(facts.directions, facts.credited | ({'score_growth'} if mode == 'replayed' else set()))
        c.sync(seconds=WEEK + 2 * 86400)
        c.ask()
        expected = 2 if mode in ('paid', 'replayed') else 1
        self.assertEqual(c.scalar('SELECT SUM(bond) FROM reward WHERE week=?', ANCHOR), expected)
        if mode == 'paid':
            self.assertEqual(c.sql('SELECT * FROM reward WHERE bond>0'), paid)
        self.stable(c)

    def test_a_refined_pb_or_crown_on_the_same_play_still_counts_once(self):
        for training, crown in REFINED:
            for interrupted in (False, True):
                with self.subTest(training=training, crown=crown, interrupted=interrupted):
                    self.refined(training, crown, interrupted)

    def refined(self, training, crown, interrupted):
        c = self.corrected(training=training, crown=crown, score=950000)
        w = c.w
        with self.unavailable(w, interrupted):
            c.ask()
            slot = c.sql('SELECT * FROM weekly_reward_opportunity')
            if interrupted and crown == 'two_fc':
                # No intermediate page. Two FCs in a one-play interval
                # cannot prove attendance until the page is restored.
                self.assertEqual(slot, [])
                self.assertEqual(c.sql('SELECT * FROM reward'), [])
        c.sync()
        c.ask()
        if interrupted and crown == 'two_fc':
            self.assertEqual(c.sql('SELECT chart,slot,growth FROM weekly_reward_opportunity'), [(CHART, 1, 8)])
        else:
            self.assertEqual(len(slot), 1)
            self.assertEqual(c.sql('SELECT * FROM weekly_reward_opportunity'), slot)
        present = practice_revision.current('practice_event')
        for kind, count in (('play', 1), ('growth-pb', 1), ('growth-crown', int(crown != 'existing'))):
            self.assertEqual(c.count(f"kind='{kind}' AND " + present), count, kind)
        pb = json.loads(c.scalar("SELECT detail FROM practice_event WHERE kind='growth-pb' AND " + present))
        self.assertEqual([pb[key]['record']['high_score'] for key in ('previous_observation', 'current_observation')],
                         [880000, 950000])
        with w.fx.reader.grant(w.fx.actor) as grant, w.engine.ledger.snapshot() as db:
            rules = json.loads(db.execute('SELECT rules FROM cycle WHERE week=?', (ANCHOR,)).fetchone()[0])
            facts = weekly_budget.bond_week(db, w.fx.player, ANCHOR, rules)
            week = chapter_evidence.summarize(db, grant, ANCHOR, ANCHOR + WEEK, w.now, breakthroughs=3)
        earned = {'replay', 'score_growth'} | ({'specialist'} if training else set())
        if crown != 'existing':
            earned.add('crown')
        self.assertEqual((facts.charts, facts.credited, facts.directions), (1, earned, earned))
        self.assertEqual(tuple(week[k] for k in ('charts', 'records', 'bests', 'goals', 'golds')), (1, 1, 1, 1, 1))
        expected = {'fc': 'full_combo', 'existing': None}.get(crown, 'dondaful_combo')
        self.assertEqual(week['crowns'], [[expected, 1]] if expected else [])
        record, = week['breakthroughs']
        self.assertEqual((record['before'], record['after'], len(record['events'])), (880000, 950000, 1))
        c.sync(seconds=WEEK + 2 * 86400)
        c.ask()
        letter = c.ask('makina 回信')
        self.assertIn('达成了 1 个目标', letter)
        self.assertIn('70,000', letter)
        self.assertNotIn('130,000', letter)
        payload = json.loads(c.scalar("SELECT payload FROM makina_review WHERE kind='week' AND start_at=?", ANCHOR))
        self.assertEqual(payload['total'], dict(charts=1, goals=1, golds=1, unsure=0))
        moment, = payload['moments']
        self.assertEqual((moment['pb'], moment['crown']), ([880000, 950000], expected))
        self.assertEqual(c.scalar('SELECT SUM(bond) FROM reward WHERE week=?', ANCHOR), 3 if len(earned) == 4 else 2)
        self.stable(c)
        return c
