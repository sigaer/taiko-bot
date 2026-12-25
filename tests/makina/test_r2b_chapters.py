"""R2.5 chapters, anniversary letters, comparisons and habits over real settlement. Synthetic accounts only."""
import asyncio
from dataclasses import replace
from datetime import datetime
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

import test_r2_pictures
from experience_r2 import DAY, Room, save
from r2_performance import fill_history
from taiko_bot.makina import chapters, features, habits
from taiko_bot.makina.display_catalog import load_catalog
from taiko_bot.makina.features import slugs
from taiko_bot.makina.presentation import chapters as pages
from taiko_bot.makina.presentation.canvas import Canvas, WIDTH
from taiko_bot.makina.presentation.models import RenderedReply
from taiko_bot.makina.presentation.safety import check_visible
from taiko_bot.makina.qq import parse
from taiko_bot.makina.reward_weeks import SHANGHAI, WEEK, week_start


def stamp(text):
    return int(datetime.fromisoformat(text).replace(tzinfo=SHANGHAI).timestamp())


class Year(Room):
    """The same isolated room, played on given Shanghai dates."""
    def named(self, name):
        original = self.fx.publish
        self.fx.publish = lambda payload, *args, **kw: original(
            dict(payload, profile=dict(mydon_name=name)), *args, **kw)
        self.publish(self.now - 5)

    def on(self, when, song, score=None, *, synced=None, plays=1, **changes):
        at = stamp(when)
        self.now = stamp(synced) if synced else at + 600
        row = self.row(song)
        row.update(stage_cnt=row['stage_cnt'] + plays, clear_cnt=row['clear_cnt'] + plays, **changes)
        if score:
            row['high_score'] = max(score, row['high_score'])
        row['update_datetime'] = datetime.fromtimestamp(at, SHANGHAI).isoformat()
        self.publish(self.now - 5)
        return self.ask('makina 结算')

    def ask(self, text, when=None):
        if when:
            self.now = stamp(when)
        return asyncio.run(self.reply(text))

    def select(self, query, *args):
        with sqlite3.connect(self.path) as conn:
            conn.row_factory = sqlite3.Row
            return [dict(row) for row in conn.execute(query, args)]

    def reviews(self, kind):
        rows = self.select('SELECT * FROM makina_review WHERE kind=? ORDER BY start_at', kind)
        return [dict(row, payload=json.loads(row['payload'])) for row in rows]


class Base(unittest.TestCase):
    def room(self, **options):
        temp = tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR'])
        self.addCleanup(temp.cleanup)
        w = Year(temp.name, **dict(dict(spare=True), **options))
        w.ask('makina')
        return w


    def sample(self, slug, w, text):
        directory = Path(os.environ['QA_EVIDENCE_DIR']) / 'r2b-chapters'
        captured, original = [], Canvas.render

        def capture(canvas, height, *args, **kwargs):
            captured.append(canvas)
            return original(canvas, height, *args, **kwargs)

        reply = w if isinstance(w, RenderedReply) else w.ask(text)
        with patch.object(Canvas, 'render', capture):
            save(reply, directory, slug)
        self.drawn = ''.join(captured[0].strings)
        check_visible(reply.text, reply.controls)
        with Image.open(directory / (slug + '.png')) as image:
            self.assertEqual(image.width, WIDTH)
            self.assertLess(image.height, 4600)
        test_r2_pictures.R2Pictures.geometry(self, slug, captured[0])
        self.same_facts(captured[0], reply)
        for label, command in reply.controls:
            self.assertTrue(command == '推荐歌曲' or parse(command).page_name != '用法' or command in PENDING, command)
        self.assertLessEqual(len(reply.controls), 10)
        return reply

    def same_facts(self, canvas, reply):
        """Every number in the picture is also in the text reply."""
        drawn = set(re.findall(r'\d[\d,.]*\d|\d', ' '.join(canvas.strings)))
        told = set(re.findall(r'\d[\d,.]*\d|\d', reply.text))
        axis = {str(n) for n in range(1, 13)}
        short = {value[2:] for value in told if value.count('.') == 2}
        self.assertFalse(drawn - told - axis - short, reply.text)


# Commands owned by other packages of this round; the integrated branch resolves them.
PENDING = {'makina 个人回忆', 'makina 分享 周年', *(f'makina 分享 季度 {n}' for n in range(9))}
SPECIAL = dict(best_score_rank=5)


def full_year(w):
    """Practice in most weeks of a year, with one favourite, crowns, a long goal and steady new bests."""
    w.on('2026-12-23 19:00', 2, 905000)
    w.on('2026-12-29 19:00', 10, 899900)
    for week in range(12):
        day = datetime.fromtimestamp(chapters.SEASON_ANCHOR + week * WEEK + 2 * DAY, SHANGHAI).strftime('%Y-%m-%d')
        w.on(day + ' 19:00', 6, 822000 + week * 1500)
        if week % 2 == 0:
            w.on(day + ' 19:30', 10, 901000 + week * 3000)
        if week == 5:
            w.on(day + ' 20:00', 8, 930000, full_combo_cnt=1, crown='gold', best_score_rank=7)
        if week in (3, 7, 9):
            w.on(day + ' 20:30', {3: 12, 7: 14, 9: 4}[week], 951000, **SPECIAL)
    for number, day in enumerate(('2027-04-07', '2027-04-21', '2027-05-12', '2027-06-09', '2027-07-14', '2027-08-18',
                                  '2027-09-15', '2027-10-13', '2027-11-10', '2027-12-08')):
        w.on(day + ' 19:00', 10, 920000 + number * 4000)
        w.on(day + ' 19:30', (16, 18, 1, 3, 5, 7, 9, 11, 13, 15)[number], 860000 + number * 5000, **(
            dict(full_combo_cnt=1, crown='gold') if number == 5 else {}))
    return w


class Calendar(unittest.TestCase):
    def test_shared_twelve_week_calendar(self):
        self.assertEqual(datetime.fromtimestamp(chapters.SEASON_ANCHOR, SHANGHAI).isoformat(), '2027-01-04T00:00:00+08:00')
        self.assertEqual(chapters.SEASON_ANCHOR, week_start(chapters.SEASON_ANCHOR))
        self.assertEqual(chapters.season_at(chapters.SEASON_ANCHOR - 1), 0)
        for number in range(1, 40):
            first, end = chapters.season_bounds(number)
            self.assertEqual((week_start(first), end - first), (first, 12 * WEEK))
            self.assertEqual((chapters.season_at(first), chapters.season_at(end - 1), chapters.season_at(end)),
                             (number, number, number + 1))

    def test_essays_follow_the_season_and_do_not_repeat_within_eight(self):
        told = [chapters._essay(number).id for number in range(200)]
        for number, story in enumerate(told):
            self.assertNotIn(story, told[max(0, number - 7):number], number)
            first, end = chapters.season_bounds(number)
            season = chapters.voice.season_scene((first + end) // 2)
            for other in ('spring', 'summer', 'autumn', 'winter'):
                self.assertTrue(other == season or f'/{other}/' not in story, (number, story))

    def test_year_boundaries_and_leap_day(self):
        origin = stamp('2026-12-22 23:59:59')
        self.assertEqual(chapters.years_since(origin, stamp('2027-12-21 23:59:59')), 0)
        self.assertEqual(chapters.years_since(origin, stamp('2027-12-22 00:00:00')), 1)
        self.assertEqual(chapters.year_bounds(origin, 1), (stamp('2026-12-22'), stamp('2027-12-22')))
        leap = stamp('2028-02-29 12:00')
        self.assertEqual(chapters.years_since(leap, stamp('2029-02-28 23:59:59')), 0)
        self.assertEqual(chapters.years_since(leap, stamp('2029-03-01')), 1)
        self.assertEqual(chapters.year_bounds(leap, 4), (stamp('2031-03-01'), stamp('2032-02-29')))
        for number in range(1, 12):
            self.assertEqual(chapters.year_bounds(leap, number)[1], chapters.year_bounds(leap, number + 1)[0])

    def test_commands(self):
        for text, page, number in (('makina 季度', '季度', None), ('makina 季度 3', '季度', 3), ('makina 季度 第3章', '季度', 3),
                                   ('makina 季度 序章', '季度', 0), ('makina 周年', '周年', None), ('makina 周年 2', '周年', 2)):
            command = parse(text)
            self.assertEqual((command.page_name, command.number, command.verb), (page, number, 'view'))
        self.assertEqual(parse('makina 成长对照 2').page, 2)
        self.assertEqual(parse('makina 习惯提示 关').verb, 'r2.habits')
        self.assertEqual(parse('makina 习惯提示').verb, 'view')
        command = parse('makina 季度 3 随笔')
        self.assertEqual((command.page_name, command.number, command.preference), ('季度', 3, '随笔'))
        self.assertEqual(parse('makina 季度 序章 随笔').number, 0)
        for bad in ('makina 季度 随笔 3', 'makina 季度 abc', 'makina 习惯提示 也许', 'makina 季度 -1'):
            self.assertEqual(parse(bad).page_name, '用法')
        self.assertEqual({slugs()[page] for page in chapters.PAGES}, set(chapters.LAYOUTS))


class Lifecycle(Base):
    def test_full_year(self):
        w = full_year(self.room())
        self.sample('01-prologue', w, 'makina 季度 序章')
        chapter = self.sample('02-chapter-full', w, 'makina 季度 1')
        self.assertIn('2027.01.04 至 2027.03.28', chapter.text)
        self.assertIn('复合之章', chapter.text)
        self.assertIn('全连', chapter.text)
        self.assertIn('至少隔了', chapter.text)
        self.trace_season(w, 1)
        self.assertIn(('读随笔', 'makina 季度 1 随笔'), chapter.controls)
        essay = self.sample('02-chapter-essay', w, 'makina 季度 1 随笔')
        self.assertIn(chapters._essay(1).title, essay.text)
        self.assertNotIn(chapters._essay(1).title, chapter.text)
        self.assertIn(('回到第 1 章', 'makina 季度 1'), essay.controls)
        self.sample('01-prologue-essay', w, 'makina 季度 序章 随笔')
        running = self.sample('03-chapter-running', w, 'makina 季度')
        self.assertNotIn('随笔', str(running.controls))
        self.assertIn('没有随笔', self.sample('03-essay-running', w, f'makina 季度 {running.screen.feature.name[2]} 随笔').text)
        self.assertIn('进行中', running.text)
        self.assertIn('刚刚开头', running.text)
        self.assertNotIn('分享', ''.join(label for label, _ in running.controls))
        before = self.sample('04-before-anniversary', w, 'makina 周年')
        self.assertIn('2027.12.22', before.text)
        soon = w.ask('makina', '2027-12-20 09:00')
        self.assertIn('再过 2 天，就满 1 周年了。', ' '.join(row[0] for row in soon.screen.hints))
        home = w.ask('makina', '2027-12-22 09:00')
        self.assertIn('这一年写成了一封信', ' '.join(row[0] for row in home.screen.hints))
        letter = self.sample('05-letter-full', w, 'makina 周年')
        self.assertIn('2026.12.22 至 2027.12.21', letter.text)
        self.trace_year(w, letter)
        self.assertNotIn('等你来拆', ' '.join(row[0] for row in w.ask('makina').screen.hints))
        self.sample('06-compare', w, 'makina 成长对照')
        self.sample('07-compare-two', w, 'makina 成长对照 2')
        # The row itself follows with the next settlement, and says the same.
        w.ask('makina', '2027-12-28 09:00')
        row, = w.reviews('year')
        self.assertEqual((row['start_at'], row['end_at'], row['revision']), (stamp('2026-12-22'), stamp('2027-12-22'), 1))
        self.assertEqual(w.ask('makina 周年').text, letter.text)
        self.assertEqual([r['revision'] for r in w.reviews('season')], [1] * 5)

    def facts(self, w, low, high):
        rows = w.select('SELECT * FROM practice_event WHERE COALESCE(occurred_at,interval_start)>=? '
                        'AND COALESCE(occurred_at,interval_end)<?', low, high)
        return [dict(row, spec=json.loads(row['spec']), detail=json.loads(row['detail'])) for row in rows]

    def recount(self, rows):
        # One play may be proved again by each later sync. The source's own play counter tells them apart.
        plays = list({(row['chart'], row['detail']['current_observation']['record']['stage_cnt']): row
                      for row in rows if row['kind'] == 'play'}.values())
        def rewarded(row):
            spec = row['spec']
            return spec['behavior_category'] != 'replay' and (spec.get('action') or {}).get('kind') != 'explore_chart'
        return dict(records=len(plays), charts=len({row['chart'] for row in plays}),
                    weeks=len({row['reward_week'] for row in plays}),
                    goals=len({row['target_id'] for row in rows if row['kind'] == 'goal' and rewarded(row)}),
                    bests=len({row['chart'] for row in rows if row['kind'] == 'growth-pb'}))

    def check(self, w, payload, low, high):
        rows = self.facts(w, low, high)
        expected = self.recount(rows)
        self.assertEqual({key: len(payload[key]) if key == 'weeks' else payload[key] for key in expected}, expected)
        self.assertEqual(sum(count for _, count, _ in payload['weeks']) + payload['loose'], payload['records'])
        ids = {row['id']: row for row in rows}
        for moment in payload['moments']:
            self.assertTrue(set(moment['event_ids']) <= set(ids))
            if moment['pb_after']:
                scores = {row['detail']['current_observation']['record']['high_score']
                          for row in rows if row['id'] in moment['event_ids']}
                self.assertIn(moment['pb_after'], scores)
        for step in payload['breakthroughs']:
            first, last = (ids[number] for number in (step['events'][0], step['events'][-1]))
            self.assertEqual(first['detail']['previous_observation']['record']['high_score'], step['before'])
            self.assertEqual(last['detail']['current_observation']['record']['high_score'], step['after'])
        return expected

    def trace_season(self, w, number):
        low, high = chapters.season_bounds(number)
        row = next(row for row in w.reviews('season') if row['start_at'] == low)
        facts = self.check(w, row['payload'], low, high)
        text = w.ask(f'makina 季度 {number}').text
        for label, key in (('练习记录', 'records'), ('不同谱面', 'charts'), ('达成目标', 'goals'), ('刷新最佳', 'bests')):
            self.assertIn(f'{label} {facts[key]} ', text)

    def trace_year(self, w, letter):
        payload = self.payload(w, '周年', None)
        facts = self.check(w, payload, *chapters.year_bounds(payload['origin']['at'], 1))
        self.assertIn(f"一共 {facts['records']} 条，走过 {facts['charts']} 张谱面", letter.text)

    def payload(self, w, page, number):
        with w.fx.reader.grant(w.fx.actor) as grant, w.engine.ledger.snapshot() as conn:
            view = chapters._year_view if page == '周年' else chapters._season_view
            return json.loads(json.dumps(view(conn, grant, number, w.now)['payload']))

    def test_partial_year_and_missing_first_record(self):
        w = self.room(delivered=False)
        with sqlite3.connect(w.path) as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM practice_target').fetchone()[0], 0)
        w.now = stamp('2027-07-01 10:00')
        w.publish(w.now - 60)
        w.fx.offer(w.cards)
        w.deliver()
        w.ask('makina')
        for day, score in (('2027-07-08', 830000), ('2027-07-22', 845000), ('2027-08-05', 861000), ('2027-08-19', 880000)):
            w.on(day + ' 18:00', 2, score)
            w.on(day + ' 18:30', 12, score + 5000)
        text = self.sample('10-letter-partial', (w.ask('makina', '2027-12-23 10:00'), w)[1], 'makina 周年').text
        self.assertIn('最早有日期的一条在 2027.07.08', text)
        self.assertNotIn('还没有', text)
        # Without any delivery on record, the letter says which day it counts from instead.
        w = self.room(delivered=False)
        w.ask('makina', '2027-12-23 10:00')
        text = self.sample('11-letter-no-first', w, 'makina 周年').text
        self.assertIn('更早的起点没有留下完整记录', text)
        self.assertIn('2026.12.22', text)

    def test_few_records(self):
        w = self.room()
        w.named('名字特别长的合成鼓手一号')
        w.on('2027-02-03 19:00', 2, 823400)
        w.on('2027-02-03 19:20', 10, 900000)
        w.ask('makina', '2027-03-30 10:00')
        chapter = self.sample('12-chapter-few', w, 'makina 季度 1')
        self.assertIn('名字特别长', self.drawn)
        self.assertIn('短短几拍', chapter.text)
        self.assertNotIn('常客', chapter.text)
        w.ask('makina', '2027-12-23 10:00')
        letter = self.sample('13-letter-few', w, 'makina 周年')
        self.assertIn('留下了 2 条练习记录', letter.text)
        self.assertNotIn('每月的鼓点', letter.text)
        empty = self.sample('14-chapter-empty', w, 'makina 季度 2')
        self.assertIn('没有留下练习记录', empty.text)
        self.assertNotIn('值得回看', empty.text)
        self.assertNotIn('分享', ''.join(label for label, _ in empty.controls))
        self.assertIsNone(self.share(w, '季度', 2))

    def test_no_records_and_out_of_range(self):
        w = self.room()
        self.sample('15-running-empty', w, 'makina 季度')
        self.sample('16-first-day', w, 'makina 周年')
        self.sample('17-future', w, 'makina 季度 9')
        self.assertIn('起点已经记好', self.sample('18-compare-start', w, 'makina 成长对照').text)
        self.sample('19-year-future', w, 'makina 周年 3')
        w = self.room(empty=True)
        self.assertIn('还没有可以对照', self.sample('20-compare-empty', w, 'makina 成长对照').text)
        self.assertIn('成长对照', self.sample('21-compare-page-out', w, 'makina 成长对照 7').text)
        w.ask('makina', '2027-06-30 10:00')
        w.ask('makina', '2027-12-25 10:00')
        self.assertIn('没有找到练习记录', self.sample('22-letter-empty', w, 'makina 周年').text)

    def test_long_interruption_states_dates_only(self):
        w = self.room()
        for day, score in (('2026-12-24', 830000), ('2027-01-06', 836000), ('2027-01-13', 841000), ('2027-08-25', 846000),
                           ('2027-09-01', 850000)):
            w.on(day + ' 19:00', 2, score)
        w.ask('makina', '2027-12-23 10:00')
        text = self.sample('23-letter-gap', w, 'makina 周年').text
        self.assertIn('2027.01.13 到 2027.08.25 之间没有新的练习记录', text)
        for word in ('忙', '累', '放弃', '好久', '缺席', '终于回来', '坚持', '努力', '想念'):
            self.assertNotIn(word, text)
        shared = self.share(w, '周年', None)
        self.assertNotIn('之间没有', pages._card(shared).transcript())

    def test_late_evidence_updates_the_same_row(self):
        w = self.room()
        w.on('2027-02-03 19:00', 2, 823400)
        w.on('2027-02-10 19:00', 10, 900000)
        w.ask('makina', '2027-04-06 10:00')
        first = w.reviews('season')
        self.assertEqual([row['revision'] for row in first], [1, 1])
        w.ask('makina 季度 1')
        w.on('2027-04-07 19:00', 12, 830000)
        self.assertEqual(w.reviews('season'), first)
        w.on('2027-03-26 19:00', 14, 905000, synced='2027-04-12 10:00')
        prologue, second = w.reviews('season')
        self.assertEqual(prologue, first[0])
        self.assertEqual((second['revision'], second['created_at']), (2, first[1]['created_at']))
        self.assertEqual(second['payload']['records'], 3)
        self.assertGreater(second['updated_at'], first[1]['updated_at'])
        text = self.sample('24-revised', w, 'makina 季度 1').text
        self.assertIn('2027.04.12 补进了晚到的练习记录', text)
        w.ask('makina 结算')
        self.assertEqual(w.reviews('season'), [prologue, second])
        self.trace_season(w, 1)

    def test_a_play_on_each_side_of_the_boundary(self):
        w = self.room()
        w.on('2027-03-28 23:59:59', 2, 830000)
        w.on('2027-03-29 00:00:00', 10, 900000)
        w.ask('makina', '2027-04-06 10:00')
        self.assertEqual(self.payload(w, '季度', 1)['records'], 1)
        self.assertEqual(self.payload(w, '季度', 2)['records'], 1)
        # Two plays seen only as an interval over the boundary belong to neither chapter.
        w = self.room()
        w.now = stamp('2027-03-28 12:00')
        w.publish(w.now - 5)
        w.ask('makina')
        w.on('2027-03-29 12:00', 2, 830000, plays=2)
        w.ask('makina', '2027-04-06 10:00')
        for number in (1, 2):
            self.assertEqual(self.payload(w, '季度', number)['bests'], 0)

    def share(self, w, kind, number):
        with w.fx.reader.grant(w.fx.actor) as grant, w.engine.ledger.snapshot() as conn:
            return chapters.share_card(conn, grant, kind, number, w.now)

    def test_share_cards_carry_no_identity(self):
        w = self.room()
        w.named('秘密鼓手')
        w.on('2027-02-03 19:00', 2, 905000)
        w.on('2027-02-10 19:00', 10, 941000)
        w.on('2027-02-17 19:00', 8, 930000, full_combo_cnt=1, crown='gold', best_score_rank=7)
        w.on('2027-02-24 19:00', 2, 912000)
        w.ask('makina', '2027-12-23 10:00')
        for slug, kind, number in (('25-share-season', '季度', 1), ('26-share-year', '周年', None)):
            card = self.share(w, kind, number)
            self.assertTrue(card.shared)
            self.assertEqual(card.controls, ())
            self.assertTrue(all(row.number is None for row in card.moments))
            for secret in ('秘密鼓手', w.fx.player, w.fx.actor, 'publication', 'song:'):
                self.assertNotIn(secret, repr(card))
            page = 'anniversary' if kind == '周年' else 'season'
            own = w.ask('makina 季度 1')
            self.assertEqual(own.player, '秘密鼓手')
            screen = own.screen
            reply = replace(pages.render(replace(screen, page=page, feature=card)), player=own.player)
            self.sample(slug, reply, '')
            self.assertNotIn('秘密鼓手', self.drawn)
            self.assertNotIn('秘密鼓手', reply.text)
        self.assertIsNone(self.share(w, '季度', 99))
        self.assertIsNone(self.share(w, '回忆', 1))

    def test_other_accounts_never_enter(self):
        w = self.room()
        w.on('2027-02-03 19:00', 2, 905000)
        w.ask('makina', '2027-04-06 10:00')
        mine = self.payload(w, '季度', 1), w.ask('makina 成长对照').text
        with sqlite3.connect(w.path) as conn:
            conn.execute("INSERT INTO player SELECT 'other',1,first_publication,last_publication FROM player")
            conn.execute("""INSERT INTO practice_event(player,chart,kind,event_key,publication,grade,occurred_at,
                interval_start,interval_end,reward_week,spec,detail,observed_at) SELECT 'other','song:16:course:4',kind,
                event_key,publication,grade,occurred_at,interval_start,interval_end,reward_week,spec,detail,observed_at
                FROM practice_event WHERE target_id IS NULL""")
            conn.execute("INSERT INTO practice_observation SELECT 'other',chart,started_at,baseline,observation "
                         'FROM practice_observation')
            conn.execute("INSERT INTO makina_review SELECT 'other',kind,start_at,end_at,'x','{}',1,1,9 FROM makina_review")
            conn.execute("INSERT INTO makina_setting VALUES('other','habits','off',1)")
        with patch.object(chapters, '_stored', return_value=None):
            self.assertEqual(self.payload(w, '季度', 1), mine[0])
        self.assertEqual((self.payload(w, '季度', 1), w.ask('makina 成长对照').text), mine)
        self.assertNotIn('已关闭', w.ask('makina 习惯提示').text)

    def test_reads_do_not_grow_with_older_history(self):
        w = self.room()
        for day in ('2027-04-07', '2027-04-14', '2027-04-21'):
            w.on(day + ' 19:00', 2, 830000 + int(day[-2:]) * 100)
        w.ask('makina')
        pages_seen = ('makina 季度', 'makina 季度 1', 'makina 周年', 'makina 成长对照', 'makina 习惯提示', 'hints')
        small = {text: self.steps(w, text) for text in pages_seen}
        fill_history(w.path, chapters.SEASON_ANCHOR - 60 * WEEK, 30_000)
        with sqlite3.connect(w.path) as conn:
            # Real goals have a start, and follow the first ones.
            conn.execute('UPDATE practice_target SET id=100000-id,started_at=? WHERE id<0', (w.now,))
            conn.execute('DROP TRIGGER makina_visit_no_update')
            conn.execute('UPDATE makina_visit SET delivered_at=? WHERE id<0', (w.now - 40 * DAY,))
        for text, steps in small.items():
            self.assertLess(self.steps(w, text), steps + 400, text)

    def steps(self, w, text):
        count = 0
        with w.fx.reader.grant(w.fx.actor) as grant, w.engine.ledger.snapshot() as conn:
            def tick():
                nonlocal count
                count += 1
            conn.set_progress_handler(tick, 10)
            if text == 'hints':
                tuple(chapters.hints(conn, grant, {}, w.now))
            else:
                state = dict(profile=dict(bond_level=1))
                chapters.project(chapters.attach(conn, grant, state, parse(text), w.now), state,
                                 load_catalog(grant._songs))
            conn.set_progress_handler(None, 0)
        return count * 10


class Hints(Base):
    def test_finished_chapter_is_announced_until_opened(self):
        w = self.room()
        w.on('2027-02-03 19:00', 2, 905000)
        def shown():
            return [row[2] for row in w.ask('makina').screen.hints]
        w.now = stamp('2027-03-29 08:00')
        self.assertIn('makina 季度 1', shown())
        w.ask('makina 季度 1')
        self.assertNotIn('makina 季度 1', shown())
        w = self.room()
        w.on('2027-02-03 19:00', 2, 905000)
        w.now = stamp('2027-04-12 00:00')
        self.assertNotIn('makina 季度 1', shown())
        w = self.room()
        w.now = stamp('2027-03-29 08:00')
        self.assertFalse([command for command in shown() if '季度' in command])

    def test_an_unreadable_row_does_not_hide_the_rest(self):
        w = self.room()
        w.on('2027-02-03 19:00', 2, 905000)
        at = stamp('2027-02-04')
        with sqlite3.connect(w.path) as conn:
            for kind in ('play', 'goal', 'growth-pb', 'growth-crown'):
                conn.execute("""INSERT INTO practice_event(player,chart,kind,event_key,publication,grade,occurred_at,
                reward_week,spec,detail,observed_at) SELECT player,'song:2:course:4',?,?,'p','A',?,?,
                '[]','{',? FROM player""", (kind, kind, None if kind == 'play' else at, week_start(at), at))
        self.assertIn('练习记录 1 条', w.ask('makina 季度').text)
        self.assertIn('习惯提示已打开', w.ask('makina 习惯提示').text)


class Habit(Base):
    def test_threshold_sample_and_switch(self):
        w = self.room()
        w.on('2027-02-03 19:00', 6, 823000)
        self.assertNotIn('最近四周里', w.ask('makina 习惯提示').text)
        w.on('2027-02-03 19:30', 2, 824000)
        w.on('2027-02-10 19:00', 6, 825000)
        w.on('2027-02-10 19:30', 2, 826000)
        w.on('2027-02-17 19:00', 6, 827000)
        text = self.sample('30-habits', w, 'makina 习惯提示').text
        self.assertIn('最近四周里有三周练过复合专项', text)
        self.assertIn('依据 3 条专项练习记录', text)
        self.assertIn('最近四周里有三周练过复合专项', w.ask('makina 成长对照').text)
        self.assertIn('最近四周里有三周练过复合专项', w.ask('makina 季度').text)
        off = self.sample('31-habits-off', w, 'makina 习惯提示 关')
        self.assertIn('已关闭', off.text)
        for page in ('makina 成长对照', 'makina 季度', 'makina 习惯提示'):
            self.assertNotIn('最近四周里', w.ask(page).text)
        with w.fx.reader.grant(w.fx.actor) as grant, w.engine.ledger.snapshot() as conn:
            self.assertEqual(habits.mention(conn, w.fx.player, w.now, load_catalog(grant._songs)), '')
        self.assertIn('复合专项', w.ask('makina 习惯提示 开').text)
        self.assertEqual(w.select("SELECT value FROM makina_setting WHERE name='habits'"), [{'value': 'on'}])
        w.ask('makina', '2027-04-01 10:00')
        self.assertNotIn('最近四周里', w.ask('makina 习惯提示').text)
        self.assertEqual(features.owner('习惯提示'), chapters)
