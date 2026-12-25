"""R2.1 weekly bond rule, cutover, stages, stories, names and gifts. Synthetic accounts only."""
import asyncio
from importlib.util import find_spec
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from experience import World, iso
from experience_r2 import save
from PIL import Image
import test_r2_pictures
from scripts.makina import simulate_bond, simulate_bond_r2
from taiko_bot.makina import bond_catalog, relationship, story_book, weekly_budget
from taiko_bot.makina.continuous_schema import migrate_continuous
from taiko_bot.makina.economy import load_rules
from taiko_bot.makina.ledger import credit, observe_player
from taiko_bot.makina.presentation.canvas import Canvas, WIDTH
from taiko_bot.makina.reward_weeks import WEEK, week_start
from taiko_bot.makina.service import handle_text
from taiko_bot.makina.weekly_budget import BondWeek, ensure_week, ways

DAY = 86400
RULE = bond_catalog.TABLES[0]
SCORE = dict(high_score=970000, best_score_rank=5, full_combo_cnt=1, crown='gold')
SIX = {1, 2, 3, 4, 5, 7}


def facts(charts, credited, directions, long=False):
    return BondWeek(charts, frozenset(range(credited)), frozenset(range(directions)), long)


class Rule(unittest.TestCase):
    def test_new_weeks_never_pay_less_than_the_old_rule(self):
        old = load_rules()
        new = dict(old, weekly_bond=RULE)
        for charts in range(1, 20):
            for credited in range(6):
                for directions in range(max(1, credited), 6):
                    for long in (False, True):
                        week = facts(charts, credited, directions, long)
                        same = simulate_bond.Practice(charts, credited, directions, long)
                        self.assertEqual(week.value(old), same.current(old))
                        self.assertEqual(week.value(new), min(4, max(same.current(old), same.proposed())))
                        self.assertGreaterEqual(week.value(new), week.value(old))
        self.assertEqual(facts(0, 0, 0).value(new), 0)

    def test_every_suggested_route_really_adds_a_point(self):
        for rules in (load_rules(), dict(load_rules(), weekly_bond=RULE)):
            for charts in range(9):
                for credited in range(min(6, charts * 5 + 1)):
                    for directions in range(credited, 6 if charts else 1):
                        for long in (False, True):
                            week = facts(charts, credited, directions, long)
                            value, routes = week.value(rules), ways(week, rules, True)
                            if value == 4:
                                continue
                            self.assertTrue(any(r is not None for r in routes), week)
                            more, kinds, fresh = routes
                            for add, wider, slot in ((more, 0, 0), (0, kinds, 0), (0, fresh, fresh)):
                                if add is None or wider is None:
                                    continue
                                if not add and not wider:
                                    continue
                                after = facts(charts + add, credited + (slot or 0), min(5, directions + wider), long)
                                self.assertGreater(after.value(rules), value, (week, routes))

    def test_catalog_dates_stages_and_stories(self):
        start, table = bond_catalog.SCHEDULE[0]
        self.assertEqual(start, week_start(start))
        self.assertIsNone(bond_catalog.table(start - 1))
        self.assertIs(bond_catalog.table(start), table)
        self.assertEqual(table['thresholds'], simulate_bond.THRESHOLDS)
        self.assertEqual([s.name for s in bond_catalog.STAGES], [name for _, name in simulate_bond.STAGES])
        with self.assertRaises(ValueError):
            bond_catalog.scheduled((dict(RULE, starts='2027-01-05'),))
        self.assertEqual({p.id for p in bond_catalog.PAGES}, {id for id in story_book.STORIES if not id.startswith('letter/')})
        self.assertEqual([p.number for p in bond_catalog.PAGES], list(range(1, 17)))
        self.assertEqual(len({g.item for g in bond_catalog.GIFTS}), 14)

    @unittest.skipUnless(find_spec('taiko_bot.makina.wardrobe_catalog'), 'wardrobe package not merged yet')
    def test_gifts_match_the_wardrobe(self):
        from taiko_bot.makina import wardrobe_catalog
        for gift in bond_catalog.GIFTS:
            item = wardrobe_catalog.BY_ID[gift.item]
            self.assertEqual((gift.name, gift.kind), (item.name, wardrobe_catalog.KINDS[item.kind]))

    def test_names(self):
        for value, expected in (('小夏', '小夏'), ('  Don  Chan ', 'Don Chan'), ('Ｋａｚｕ', 'Kazu'), ('ドンちゃん', 'ドンちゃん'),
                                ('太鼓・一号', '太鼓・一号')):
            self.assertEqual(relationship.check_name(value), (expected, ''))
        for value in ('', ' ', '@全体成员', '<@123>', '[CQ:at,qq=1]', 'a.cn', 'http://x', '小\u200b夏', '小\u202e夏', '**粗**',
                      '`x`', '#标题', '小夏\u0301\u0301', '🥁', 'EXP', 'T1', 'Publication', '-', '小/夏', '](x', '()', '؀'):
            with self.subTest(value=value):
                self.assertEqual(relationship.check_name(value), ('', 'name_invalid'))
        self.assertEqual(relationship.check_name('一二三四五六七八九十一二三'), ('', 'name_length'))
        self.assertEqual(relationship.address({}, '走吧'), '走吧')
        self.assertEqual(relationship.address(dict(nickname='小夏'), '走吧'), '小夏，走吧')

    def test_report_reproduces(self):
        report = Path(__file__).resolve().parents[2] / 'reports/makina/r2-round2-bond.md'
        self.assertIn(simulate_bond_r2.tables(), report.read_text(encoding='utf-8'))


class Case(unittest.TestCase):
    def world(self, **options):
        scratch = tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR'])
        self.addCleanup(scratch.cleanup)
        self.w = World(scratch.name, spare=True, **options)
        self.week = week_start(self.w.now)
        return self.w

    def start(self, week):
        """The new table from this Monday on, by injection only."""
        patcher = patch.object(bond_catalog, 'SCHEDULE', ((week, RULE),))
        patcher.start()
        self.addCleanup(patcher.stop)

    def send(self, text='makina', *, key=None, fail=False):
        replies = []

        async def receive(reply, verify):
            verify()
            if fail:
                raise TimeoutError
            replies.append(reply)
        w = self.w
        asyncio.run(handle_text(w.fx.actor, text, w.fx.reader, w.engine, None, send_rendered=receive,
                                request_key=key, clock=lambda: w.now))
        return replies[0] if replies else None

    def play(self, songs, *, at=None, **values):
        w = self.w
        w.now += 120
        for row in w.rows:
            if row['song_no'] in songs:
                row.update(stage_cnt=row['stage_cnt'] + 1, clear_cnt=row['clear_cnt'] + 1,
                           update_datetime=iso(at if at is not None else w.now - 20), **values)
        w.publish(w.now - 5)
        w.fx.offer(World.pool(spare=True))
        self.send('makina 结算')

    def rows(self, query, *args):
        with self.w.engine.ledger.snapshot() as conn:
            return [tuple(row) for row in conn.execute(query, args)]

    def bond(self, week=None):
        return self.rows('SELECT COALESCE(SUM(bond),0) FROM reward WHERE week=?', self.week if week is None else week)[0][0]

    def close(self, week=None):
        self.w.now = max(self.w.now, (self.week if week is None else week) + WEEK + DAY)
        self.send('makina 结算')
        self.send('makina 结算')
        return self.bond(week)

    def give(self, *, bond=0, exp=0):
        """An earlier synthetic balance, dated before the next settlement."""
        w = self.w
        with w.fx.reader.grant(w.fx.actor) as grant, w.engine.ledger.transaction() as conn:
            migrate_continuous(conn)
            observe_player(conn, grant, w.now)
            rules = load_rules()
            prior = self.week - 4 * WEEK
            with patch.object(bond_catalog, 'SCHEDULE', ()):
                ensure_week(conn, grant, prior, w.now, rules, w.engine.policy)
            credit(conn, w.fx.player, dict(week=prior), rules, 'Fixture', f'opening/{w.now}', w.now, '', '', exp=exp, bond=bond)
        w.now += 5


class Settlement(Case):
    def test_combination_across_actual_weeks(self):
        for songs, values, expected in (({2}, {}, 1), ({1, 2, 3}, {}, 2), (SIX, {}, 3), (SIX, SCORE, 4),
                                        ({6}, SCORE, 3), ({6, 19}, SCORE, 4)):
            with self.subTest(songs=songs, values=bool(values)):
                self.world()
                self.start(self.week)
                self.send()
                self.play(songs, **values)
                self.assertEqual(self.bond(), 0)
                self.assertEqual(self.close(), expected)
                self.assertEqual(self.rows('SELECT bond FROM profile')[0][0], expected)

    def test_a_week_opened_before_the_deployment_keeps_its_rules(self):
        self.world()
        self.send()  # the old build creates this week
        self.start(self.week)
        self.play({1, 2, 3})
        self.assertNotIn('张不同谱面', self.send('makina 羁绊').text)
        self.assertEqual(self.close(), 0)
        following = self.week + WEEK
        self.play({1, 2, 3})
        self.assertEqual(self.close(following), 2)
        self.assertEqual(self.bond(), 0)

    def test_late_sync_uses_the_rules_of_the_week_that_was_played(self):
        w = self.world()
        cutover = self.week + WEEK
        self.start(cutover)
        self.send()
        w.now = cutover + 2 * DAY
        self.play({1, 2, 3}, at=cutover - 60)
        self.assertEqual((self.bond(), self.bond(cutover)), (0, 0))
        self.play({6}, at=cutover - 30, **SCORE)
        self.assertEqual(self.rows("SELECT DISTINCT rule_version FROM reward WHERE bond>0 AND week=?", self.week),
                         [(w.engine.policy.version,)])
        self.play({1, 2, 3})
        self.assertEqual(self.close(cutover), 2)
        self.assertEqual(self.rows("SELECT rule_version FROM reward WHERE bond>0 AND week=?", cutover), [(RULE['version'],)])

    def test_late_facts_without_a_slot_top_up_a_closed_week_once(self):
        self.world()
        self.start(self.week)
        self.send()
        self.play(SIX)
        self.assertEqual(self.close(), 3)
        self.play({2}, at=self.week + WEEK - 30, **SCORE)  # same chart, so no new slot
        self.assertEqual(self.bond(), 4)
        self.send('makina 结算')
        self.assertEqual(self.bond(), 4)
        self.assertEqual([r[0] for r in self.rows('SELECT bond FROM reward WHERE bond>0 ORDER BY id')], [3, 1])

    def test_a_week_closed_by_the_earlier_release_is_made_up_once(self):
        self.world()
        self.start(self.week)
        self.send()
        self.play({1, 2, 3})
        with patch.object(weekly_budget, '_award_bond', lambda *args: None):  # the older rule pays nothing for these
            self.assertEqual(self.close(), 0)
        self.w.now += 3 * WEEK
        for _ in range(3):
            self.send('makina 结算')
        self.assertEqual([r[0] for r in self.rows('SELECT bond FROM reward WHERE bond>0')], [2])

    def test_a_long_challenge_replaces_the_third_direction_and_is_not_paid_twice(self):
        for late, expected in ((-1, 1), (0, 2)):
            w = self.world()
            sent = w.now
            at = sent + 30 * DAY + late
            self.start(week_start(at))
            self.send()
            w.now = at + 30
            self.play({2}, at=at, high_score=905000)
            page = self.send('makina 羁绊').text
            self.assertEqual('✓ 练过 3 种方向，或完成长期挑战  长期挑战' in page, late == 0)
            self.assertEqual(self.close(week_start(at)), expected)
        w = self.world()
        w.now += 30 * DAY
        self.start(week_start(w.now))
        self.play(SIX, **SCORE)
        self.assertEqual(self.close(week_start(w.now)), 4)

    def test_break_max_level_and_replayed_settlement(self):
        w = self.world()
        self.start(self.week)
        self.give(bond=145)
        self.send()
        self.play({2})
        self.assertEqual(self.close(), 1)
        before = self.rows('SELECT exp,sand,bond FROM profile')
        w.now += 8 * WEEK
        self.send()
        self.assertEqual(self.rows('SELECT exp,sand,bond FROM profile'), before)
        page = self.send('makina 羁绊')
        self.assertIn('长久的陪伴', page.text)
        self.assertIn('最后一个阶段', page.text)


class Cutover(Case):
    def test_lower_thresholds_wait_for_the_first_new_week_and_are_not_called_progress(self):
        w = self.world()
        cutover = self.week + WEEK
        self.start(cutover)
        self.give(bond=28, exp=2000)
        first = self.send('makina 羁绊')
        self.assertIn('默契萌芽', first.text)
        self.assertEqual(self.rows("SELECT value FROM makina_setting WHERE name='bond.adjusted'"), [])
        w.now = cutover + DAY + 60
        with self.assertRaises(TimeoutError):
            self.send(fail=True)
        home = self.send()
        self.assertNotIn('羁绊到 5 级', home.text)
        with w.fx.reader.grant(w.fx.actor) as grant:
            state = w.engine.execute(grant, now=w.now, validate=grant.verify, page_name='主页')
        self.assertEqual((state['profile']['bond'], state['profile']['bond_level'], state['profile']['bond_name'],
                          state['profile']['bond_adjusted']), (28, 5, '值得信赖', 5))
        self.assertIn('羁绊阶段的门槛调低了', state['hints'][0].text)
        page = self.send('makina 羁绊')
        self.assertIn('已有点数没有变', page.text)
        with w.fx.reader.grant(w.fx.actor) as grant:
            state = w.engine.execute(grant, now=w.now, validate=grant.verify, page_name='主页')
        self.assertFalse(any('门槛' in hint.text for hint in state['hints']))

    def test_points_paid_by_the_first_new_settlement_are_real_progress(self):
        w = self.world()
        cutover = self.week + WEEK
        self.start(cutover)
        self.give(bond=26)
        self.send()
        self.play({6}, **SCORE)  # three points under the old rule, paid after the changeover
        w.now = cutover + DAY + 60
        self.assertIn('羁绊到 5 级', self.send().text)
        self.assertEqual(self.rows("SELECT value FROM makina_setting WHERE name='bond.adjusted'"), [('0',)])
        self.assertEqual(self.bond(), 3)

    def test_a_stage_also_reached_under_the_old_thresholds_is_celebrated(self):
        w = self.world()
        cutover = self.week + WEEK
        self.start(cutover)
        self.give(bond=33)
        self.send()
        self.play({6}, **SCORE)
        w.now = cutover + DAY + 60
        self.assertIn('羁绊到 5 级', self.send().text)  # 33 + 3 passes the old 35 as well as the new 28
        self.assertEqual(self.rows("SELECT value FROM makina_setting WHERE name='bond.adjusted'"), [('0',)])

    def test_existing_and_new_levels_receive_each_gift_once(self):
        w = self.world()
        self.start(self.week)
        self.give(bond=28, exp=1000)
        self.send()
        held = "SELECT item_id,source_reference FROM inventory_entitlement WHERE source_reference LIKE ?"
        self.assertEqual({s for _, s in self.rows(held, 'bond/%')}, {'bond/4', 'bond/5'})
        levels = {s for _, s in self.rows(held, 'level/%')}
        self.assertIn('level/8', levels)
        before = self.rows('SELECT * FROM inventory_entitlement')
        self.play({2})
        self.send('makina 结算')
        self.assertEqual([r for r in self.rows('SELECT * FROM inventory_entitlement') if '_' in r[1]
                          and r[3].startswith(('level', 'bond'))], [r for r in before if r[3].startswith(('level', 'bond'))])
        self.give(exp=8410, bond=200)
        w.now += WEEK
        self.send()
        granted = self.rows(held, 'level/%') + self.rows(held, 'bond/%')
        self.assertEqual(sorted(granted), sorted((g.item, g.source) for g in bond_catalog.GIFTS))
        self.assertIn('已收到 20/20', self.send('makina 成长礼物').text)


class Pages(Case):
    def test_new_player_can_open_every_page(self):
        self.world(empty=True)
        self.assertIn('初次见面', self.send('makina 羁绊').text)
        self.assertIn('桌上的两根鼓棒', self.send('makina 故事 1').text)
        self.assertIn('羁绊 2 级后就能翻开', self.send('makina 故事 2').text)
        self.assertIn('没有找到这一篇', self.send('makina 故事 99').text)
        self.assertIn('可以翻开 1/16', self.send('makina 故事').text)
        self.assertIn('已收到 0/20', self.send('makina 成长礼物').text)
        self.assertIn('现在是 1 级', self.send('makina 称呼').text)
        self.assertIn('没有保存', self.send('makina 称呼 小夏').text)
        self.assertEqual(self.rows("SELECT * FROM makina_setting WHERE name='nickname'"), [])

    def test_name_is_saved_shown_and_reset(self):
        self.world()
        self.start(self.week)
        self.give(bond=8)
        self.assertIn('记住啦', self.send('makina 称呼 小夏').text)
        self.assertIn('小夏，', self.send('makina 羁绊').text)
        self.assertIn('这次没有保存', self.send('makina 称呼 [CQ:at,qq=all]').text)
        self.assertIn('太长', self.send('makina 称呼 一二三四五六七八九十一二三').text)
        self.assertEqual(self.rows("SELECT value FROM makina_setting WHERE name='nickname'"), [('小夏',)])
        self.assertIn('恢复成默认', self.send('makina 称呼 默认').text)
        self.assertNotIn('小夏', self.send('makina 羁绊').text)

    def hints(self):
        w = self.w
        with w.fx.reader.grant(w.fx.actor) as grant:
            state = w.engine.execute(grant, now=w.now, validate=grant.verify, page_name='主页')
            with w.engine.ledger.snapshot() as conn:
                return {hint.command: hint.text for hint in relationship.hints(conn, grant, state, w.now)}

    def test_hints_end_only_after_the_page_was_delivered(self):
        self.world()
        self.start(self.week)
        self.give(bond=16, exp=300)
        found = self.hints()
        self.assertEqual({'makina 成长礼物', 'makina 故事', 'makina 称呼'}, found.keys() - {'makina 羁绊'})
        with self.assertRaises(TimeoutError):
            self.send('makina 成长礼物', fail=True)
        self.assertEqual(self.hints(), found)
        for command in found:
            self.send(command)
        self.assertEqual(self.hints(), {})
        self.assertIn('可以翻开', self.send('makina 故事').text)
        self.send('makina 故事 1')
        self.assertIn('桌上的两根鼓棒 · 已读', self.send('makina 故事').text)

    def sample(self, slug, text):
        captured, original = [], Canvas.render

        def capture(canvas, height, *args, **kwargs):
            captured.append(canvas)
            return original(canvas, height, *args, **kwargs)
        directory = Path(os.environ['QA_EVIDENCE_DIR']) / 'bond-samples'
        reply = self.send(text)
        with patch.object(Canvas, 'render', capture):
            save(reply, directory, slug)
        self.assertLessEqual(len(reply.controls), 10)
        with Image.open(directory / (slug + '.png')) as image:
            self.assertEqual(image.width, WIDTH)
        canvas = captured[0]
        test_r2_pictures.R2Pictures.geometry(self, slug, canvas)
        squeezed = ''.join(reply.text.split())
        for value in canvas.strings:
            if len(value) > 12 and '…' not in value and value not in ('MY MAKINA',):
                self.assertIn(''.join(value.split()), squeezed)
        return reply

    def test_pictures(self):
        self.world()
        self.sample('01-old-rule', 'makina 羁绊')
        self.sample('02-stories-new', 'makina 故事')
        self.sample('03-locked', 'makina 故事 4')
        self.sample('04-name-locked', 'makina 称呼 小夏')
        self.world()
        self.start(self.week)
        self.give(bond=29, exp=1400)
        self.sample('05-empty-week', 'makina 羁绊')
        self.play({6, 19}, **SCORE)
        self.send('makina 称呼 小夏')
        self.sample('06-higher-old', 'makina 羁绊')
        self.sample('07-gifts', 'makina 成长礼物')
        self.sample('08-story', 'makina 故事 3')
        self.sample('09-chapter', 'makina 故事 12')
        self.sample('10-stories', 'makina 故事')
        self.sample('11-name', 'makina 称呼 练习室的小夏同学')
        self.sample('12-name-bad', 'makina 称呼 @所有人')
        self.w.now = self.week + WEEK + 3600
        self.play({1, 2})
        self.sample('13-pending', 'makina 羁绊')
        self.world()
        self.start(self.week)
        self.give(bond=150, exp=9000)
        self.play(SIX, **SCORE)
        self.sample('14-last-stage', 'makina 羁绊')
        self.sample('15-all-gifts', 'makina 成长礼物')


if __name__ == '__main__':
    unittest.main()
