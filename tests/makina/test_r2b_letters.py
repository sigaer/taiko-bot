"""Weekly letters, monthly reviews and the next-session list over real delivery and settlement."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

from experience_r2 import DAY, Room, save
from taiko_bot.makina import checklist, correspondence, voice
from taiko_bot.makina.display_catalog import load_catalog
from taiko_bot.makina.native import NativeGrant
from taiko_bot.makina.presentation.canvas import Canvas, WIDTH
from taiko_bot.makina.presentation.safety import check_visible
from taiko_bot.makina.qq import parse
from taiko_bot.makina.reward_weeks import WEEK, week_start
from taiko_bot.makina.service import settle_for_sheet
from taiko_bot.portfolio.acceptance import digest

FROZEN = ('reward', 'practice_target', 'practice_target_exposure', 'practice_event', 'practice_observation', 'mission',
          'profile', 'weekly_reward_opportunity', 'inventory_entitlement', 'purchase')


def stamp(local):
    return int(datetime.fromisoformat(local + '+08:00').timestamp())


def chart(song):
    return f'song:{song}:course:4'


class Correspondence(unittest.IsolatedAsyncioTestCase):
    def room(self, **options):
        temp = tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR'])
        self.addCleanup(temp.cleanup)
        self.w = Room(temp.name, **options)
        self.passive()
        return self.w

    def passive(self):
        w = self.w
        settle_for_sheet(w.fx.reader, w.fx.actor, w.fx.player, w.engine, w.now)

    def sql(self, query, *args):
        with self.w.engine.ledger.snapshot() as conn:
            return [tuple(row) for row in conn.execute(query, args)]

    def reviews(self, kind='week'):
        return self.sql('SELECT start_at,basis,payload,created_at,updated_at,revision FROM makina_review '
                        'WHERE kind=? ORDER BY start_at', kind)

    def frozen(self):
        return {table: self.sql(f'SELECT * FROM {table}') for table in FROZEN}

    def numbers(self):
        with self.w.engine.ledger.snapshot() as conn:
            return [(row['number'], row['chart']) for row in checklist.entries(conn, self.w.fx.player)]

    def target(self, song):
        return self.sql("SELECT id FROM practice_target WHERE json_extract(spec,'$.chart')=?", chart(song))[0][0]

    def practice_at(self, when, *songs, delay=20, settle=True, **changes):
        """One dated play, seen by the bot `delay` seconds later."""
        self.w.now = max(self.w.now, when + delay - 120)
        self.w.practice(*songs, when=when, **changes)
        if settle:
            self.passive()

    def next_week(self, offset=10 * 3600):
        self.w.now = week_start(self.w.now) + WEEK + offset

    def hints(self):
        w = self.w
        with w.fx.reader.grant(w.fx.actor) as grant, w.engine.ledger.snapshot() as conn:
            return [hint.command for hint in correspondence.hints(conn, grant, {}, w.now)]


class LetterTests(Correspondence):
    QUIET = tuple(line.text for line in voice.options('week_letter_open', dict(quiet=True), 1))

    def quiet(self, text):
        """An empty week says so once, in her words."""
        self.assertEqual(sum(line in text for line in self.QUIET), 1, text)

    async def test_letter_to_list_to_practice_to_feedback(self):
        w = self.room()
        w.practice(10, high_score=898900)
        self.passive()
        w.practice(2, high_score=945000)
        self.passive()
        self.next_week()
        self.assertIn('makina 回信', self.hints())
        letter = await w.reply('makina 回信')
        for words in ('真希奈的回信', '12月21日 至 12月27日', '一起练了 2 张不同的谱面', '达成了 1 个目标', '拿到 1 个金合格',
                      '最想记住的，是12月22日的《合成曲 2》', '写信时离普通目标还差 1,100 分'):
            self.assertIn(words, letter.text)
        self.assertNotIn('makina 回信', self.hints())
        add = next(command for _, command in letter.controls if '加入清单' in command)
        self.assertEqual(add, f'makina 加入清单 目标 {self.target(10)}')
        before = self.frozen()
        listed = await w.reply(add)
        self.assertIn('加好了，编号 1', listed.text)
        self.assertIn('加入清单后还没有新成绩', listed.text)
        self.assertEqual(before, self.frozen())
        self.assertIn('已在清单里', (await w.reply('makina 回信')).text)
        w.practice(10, high_score=899500)
        closer = await w.reply('makina 清单')
        self.assertIn('最佳多了 600 分，离普通目标还差 500 分', closer.text)
        self.assertIn(('没完成的留到下次', 'makina 延续清单'), closer.controls)
        w.practice(10, high_score=900500)
        done = await w.reply('makina 清单')
        self.assertIn('目标达成，最佳多了 1,600 分，离金合格线还差 39,500 分', done.text)
        w.practice(10, high_score=940000)
        self.assertIn('拿到金合格', (await w.reply('makina 清单')).text)
        self.assertIn('后来已经达成', (await w.reply('makina 回信')).text)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM practice_target"), [(len(before['practice_target']),)])

    async def test_single_song_is_a_short_warm_letter(self):
        w = self.room()
        w.practice(6)
        self.next_week()
        text = (await w.reply('makina 回信')).text
        self.assertIn('我们留下了《合成曲 6》', text)
        self.assertNotIn('不同的谱面', text)

    async def test_empty_week_keeps_earlier_letters_and_never_nags(self):
        w = self.room()
        w.practice(2, high_score=904000)
        self.next_week()
        first = await w.reply('makina 回信')
        self.next_week()
        self.next_week()
        self.assertNotIn('makina 回信', self.hints())
        empty = await w.reply('makina 回信')
        self.quiet(empty.text)
        self.assertNotIn('《', empty.text)
        self.assertNotIn('加入清单', str(empty.controls))
        for word in ('没来', '好久', '忘', '为什么', '应该', '失败', '错过'):
            self.assertNotIn(word, empty.text)
        self.assertIn(('查看推荐', '推荐歌曲'), empty.controls)
        self.assertIn(('上一封', 'makina 回信 1'), empty.controls)
        self.assertIn('以前的信都还在', empty.text)
        older = await w.reply('makina 回信 1')
        self.assertEqual(older.card.transcript().replace('下一封', ''), first.card.transcript())
        self.assertIn('下一封', dict(older.controls))
        self.assertEqual(len(self.reviews()), 2)  # the second absent week is the last one, the first left no letter

    async def test_before_the_first_letter_and_unknown_numbers(self):
        w = self.room()
        self.assertIn('第一封信还没有写', (await w.reply('makina 回信')).text)
        self.assertIn('第一份月报还没有写', (await w.reply('makina 月报')).text)
        self.assertEqual(self.reviews(), [])
        w.practice(2)
        self.next_week()
        self.passive()
        self.assertEqual(self.reviews(), [])  # written for a reader, never in the background
        self.assertIn('现在一共有 1 封', (await w.reply('makina 回信 9')).text)

    async def test_reading_twice_changes_nothing_and_late_scores_add_a_dated_note(self):
        w = self.room()
        w.practice(2, high_score=904000)
        self.next_week()
        first = await w.reply('makina 回信')
        row, = self.reviews()
        w.now += 3600
        again = await w.reply('makina 回信')
        self.assertIn('这次新记下了 1 次游玩', first.text)
        self.assertEqual((first.text.partition('\n本次收获\n')[0], [row]), (again.text, self.reviews()))
        late = week_start(w.now) - 3600
        self.practice_at(late, 8, delay=9 * 3600, full_combo_cnt=1, crown='gold')
        revised = await w.reply('makina 回信')
        changed, = self.reviews()
        self.assertEqual((changed[0], changed[3], changed[5]), (row[0], row[3], 2))
        self.assertTrue(revised.text.startswith(first.text.split('下次想试的话')[0].rstrip()))
        self.assertIn('补记 · 又收到这一周的 1 条游玩记录，谱面 +1、达成目标 +1', revised.text)
        self.assertIn('《合成曲 8》：拿到全连皇冠', revised.text)
        self.assertEqual((await w.reply('makina 回信')).text, revised.text.partition('\n本次收获\n')[0])
        self.assertEqual(self.reviews(), [changed])

    async def test_an_empty_letter_filled_later_still_says_so(self):
        w = self.room()
        self.next_week()
        empty = await w.reply('makina 回信')
        self.quiet(empty.text)
        self.assertNotIn('以前的信', empty.text)
        self.assertIn('想敲的时候，挑一首喜欢的就好。', empty.text)
        self.practice_at(week_start(w.now) - 7200, 2, delay=9 * 3600, high_score=904000)
        text = (await w.reply('makina 回信')).text
        self.assertIn('《合成曲 2》', text)
        self.assertIn('补记', text)
        self.assertFalse(any(line in text for line in self.QUIET), text)
        self.assertEqual([row[5] for row in self.reviews()], [2])

    async def test_evidence_across_monday_is_named_but_not_claimed(self):
        w = self.room()
        w.now += DAY
        w.publish(w.now - 5)
        self.passive()
        w.now = week_start(w.now) + WEEK + 7200
        row = w.row(10)
        row.update(stage_cnt=row['stage_cnt'] + 3, clear_cnt=row['clear_cnt'] + 3, high_score=905000)
        # Several plays and a pass somewhere between two syncs. Only the last play has a clock.
        from experience import iso
        row['update_datetime'] = iso(w.now - 100)
        w.publish(w.now - 5)
        letter = await w.reply('makina 回信')
        self.assertNotIn('合成曲 10', letter.text)
        self.assertNotIn('目标达成', letter.text)
        self.assertIn('还有 1 张谱面的新记录，时间刚好跨过了周一', letter.text)
        self.assertEqual(json.loads(self.reviews()[0][2])['counts'],
                         dict(charts=0, goals=0, golds=0, unsure=1))

    async def test_a_delisted_song_keeps_its_line_and_loses_its_button(self):
        w = self.room()
        w.practice(10, high_score=898900)
        self.passive()
        self.next_week()
        letter = await w.reply('makina 回信')
        await w.reply(next(command for _, command in letter.controls if '加入清单' in command))
        w.fx.set_offered(10, False)
        later = await w.reply('makina 回信')
        self.assertIn('已经不在曲库里', later.text)
        self.assertIn('现在不能加入清单', later.text)
        self.assertNotIn(f'目标 {self.target(10)}', str(later.controls))
        gone = await w.reply('makina 清单')
        self.assertIn('这首歌目前不能选，可以移出后换一首', gone.text)
        self.assertIn(('移出编号 1', 'makina 移出清单 1'), gone.controls)
        self.assertIn('不能选', (await w.reply(f'makina 加入清单 目标 {self.target(10)}')).text)
        self.assertEqual(json.loads(self.reviews()[0][2])['counts']['charts'], 1)

    async def test_revoked_recommendations_are_not_suggested_or_added(self):
        w = self.room()
        w.practice(10, high_score=898900)
        self.passive()
        await w.reply(f'makina 加入清单 目标 {self.target(10)}')
        self.next_week()

        def revoked(grant, actions):
            return {digest(card): 'revoked' for card in actions}
        with patch.object(NativeGrant, 'action_statuses', new=revoked):
            letter = await w.reply('makina 回信')
            self.assertNotIn('下次想试的话', letter.text)
            self.assertIn('这项目标现在不能继续', (await w.reply('makina 清单')).text)
            self.assertIn('不能选', (await w.reply(f'makina 加入清单 目标 {self.target(2)}')).text)

    async def test_long_absence_writes_only_practised_weeks_in_a_stable_order(self):
        w = self.room()
        for index in range(6):
            w.practice(2, high_score=821000 + index)
            self.passive()
            self.next_week()
        w.now += 6 * WEEK
        await w.reply('makina 回信')
        self.assertEqual(len(self.reviews()), correspondence.CATCH_UP)
        order = (await w.reply('makina 回信 1')).text
        await w.reply('makina 回信')
        self.assertEqual((await w.reply('makina 回信 1')).text, order)


    async def test_words_and_enclosed_pages_are_true_for_their_week(self):
        w = self.room()
        for index in range(3):
            w.practice(2, high_score=821000 + 1000 * index)
            self.passive()
            self.next_week()
        await w.reply('makina 回信')  # three letters at once, two of them about older weeks
        bodies = [json.loads(row[2]) for row in self.reviews()]
        for body in bodies[:-1]:
            self.assertNotIn('上周', body['opening'] + body['closing'])
            self.assertNotIn('新的一周', body['opening'])
        self.assertEqual([body['story'] for body in bodies], ['letter/first_week', '', ''])
        self.assertIn('第一封回信', (await w.reply('makina 回信 1')).text)
        self.next_week()
        self.assertIn('安静的一周', (await w.reply('makina 回信')).text)
        self.next_week()
        self.assertNotIn('安静的一周', (await w.reply('makina 回信')).text)  # not the same page twice in a row
        w.now += 6 * WEEK
        await w.reply('makina')
        self.assertIn('门没锁', (await w.reply('makina 回信')).text)

    async def test_a_first_gold_and_its_page_arrive_once_after_the_first_letter(self):
        w = self.room()
        w.practice(2, high_score=945000)
        self.passive()
        stories = []
        for index in range(4):
            self.next_week()
            letter = await w.reply('makina 回信')
            stories.append(json.loads(self.reviews()[-1][2])['story'])
            if stories[-1] == 'letter/first_gold':
                self.assertIn('第一枚金色', letter.text)
            w.practice(10, high_score=898900 + index)
            self.passive()
        self.assertEqual(stories, ['letter/first_week', 'letter/new_year', 'letter/first_gold', ''])

    async def test_keepsake_pages_need_a_date_and_wait_at_most_eight_weeks(self):
        temp = tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR'])
        self.addCleanup(temp.cleanup)
        db, end = sqlite3.connect(os.path.join(temp.name, 'pages.sqlite3')), 1000 * WEEK
        self.addCleanup(db.close)
        db.row_factory = sqlite3.Row
        db.execute('CREATE TABLE growth_memory(player,kind,occurred_at,chart,item_id)')
        db.execute('CREATE TABLE makina_review(player,kind,payload)')
        db.executemany('INSERT INTO growth_memory VALUES(?,?,?,?,?)', [
            ('p', 'fc', None, '', ''), ('p', 'long', end - 8 * WEEK - 1, '', ''),
            ('p', 'met100', None, '', f'day/{end - 60}'), ('other', 'gold', end - 60, '', '')])
        page = lambda at: correspondence._keepsake_page(db, 'p', at)
        self.assertEqual(page(end), 'letter/hundred_days')
        self.assertEqual(page(end - WEEK), 'letter/long_goal')
        db.execute('INSERT INTO makina_review VALUES(?,?,?)', ('p', 'week', '{"story":"letter/hundred_days"}'))
        self.assertEqual(page(end), '')

    async def test_new_year_page_and_facts_by_scene(self):
        w = self.room()
        w.practice(2, high_score=904000)
        self.next_week()
        await w.reply('makina 回信')
        w.now = stamp('2027-01-04T10:00:00')
        self.assertIn('新日历', (await w.reply('makina 回信')).text)
        counts = dict(charts=0, goals=0, golds=0, unsure=1)
        self.assertEqual(correspondence._facts('week', counts, [], {}, {}), {})
        self.assertEqual(correspondence._facts('week', dict(counts, unsure=0), [], {}, {}), dict(quiet=True))
        one = correspondence._facts('week', dict(counts, charts=1, unsure=0), [], {}, {})
        self.assertTrue(one['single'])
        self.assertNotIn('charts', one)
        uncertain = correspondence._facts('week', dict(counts, charts=1), [], {}, {})
        self.assertFalse(uncertain['single'])
        self.assertNotIn('charts', uncertain)

    async def test_share_shows_the_week_without_private_words(self):
        w = self.room()
        w.practice(2, high_score=945000)
        self.next_week()
        letter = await w.reply('makina 回信')
        self.assertIn(('分享这一周', 'makina 分享 回信 1'), letter.controls)
        preview = await w.reply('makina 分享 回信 1')
        self.assertIn('还没有分享', preview.text)
        shared = await w.reply('makina 确认分享')
        for words in ('《' not in shared.text, '合成曲 2' in shared.text, '练习 1 张不同的谱面' in shared.text):
            self.assertTrue(words, shared.text)
        for private in ('给你', '加入清单', '回信 1', '下次想试'):
            self.assertNotIn(private, shared.text)
        self.next_week()
        await w.reply('makina 回信')
        self.assertIn('没找到可以分享', (await w.reply('makina 分享 回信 2')).text)
        self.assertIn('没找到可以分享', (await w.reply('makina 分享 回信 9')).text)


class MonthTests(Correspondence):
    async def test_shanghai_month_edge_and_year_change(self):
        w = self.room()
        self.practice_at(stamp('2026-12-31T23:59:59'), 2, high_score=830000)
        self.practice_at(stamp('2027-01-01T00:00:00'), 4, high_score=840000)
        self.assertEqual(correspondence._month(stamp('2026-12-31T23:59:59')),
                         (stamp('2026-12-01T00:00:00'), stamp('2027-01-01T00:00:00')))
        december = await w.reply('makina 月报')
        self.assertIn('12 月月报', december.text)
        self.assertIn('合成曲 2', december.text)
        self.assertNotIn('合成曲 4', december.text)
        w.now = stamp('2027-02-01T00:00:00')
        january = await w.reply('makina 月报')
        self.assertIn('1 月月报', january.text)
        self.assertIn('合成曲 4', january.text)
        self.assertNotIn('合成曲 2', january.text)
        # One natural week holds both plays and belongs to neither month alone.
        letter = await w.reply('makina 回信')
        week = next(row for row in self.reviews() if row[0] == stamp('2026-12-28T00:00:00'))
        self.assertEqual(json.loads(week[2])['counts']['charts'], 2)
        self.assertIsNotNone(letter)

    async def test_few_records_list_facts_and_many_draw_weeks_and_trend(self):
        w = self.room(spare=True)
        w.practice(2, high_score=830000)
        self.passive()
        w.now = stamp('2027-01-05T10:00:00')
        small = await w.reply('makina 月报')
        self.assertIn('记录还不多，这里只列出确认过的事实', small.text)
        self.assertNotIn('每周练过', small.text)
        self.assertIn('820,000 → 830,000 分 · 多了 10,000 分', small.text)
        self.practice_at(stamp('2027-01-06T10:00:00'), 2, high_score=835000)
        self.practice_at(stamp('2027-01-06T12:00:00'), 2, high_score=841000)
        self.practice_at(stamp('2027-01-12T12:00:00'), 4, 6, 8, 10, full_combo_cnt=1, crown='gold')
        w.now = stamp('2027-02-01T09:00:00')
        full = await w.reply('makina 月报')
        for words in ('不同谱面 5 张', '每周练过的不同谱面', '01.01 起 · 0 张', '01.11 起 · 4 张', '合成曲 2 · 鬼谱 · 6★\n2 次新记录',
                      '830,000 → 841,000 分 · 多了 11,000 分', '全连 4 张', '练习走向', '想留下的瞬间'):
            self.assertIn(words, full.text)
        self.assertNotIn('上个月', full.text)  # one side of the comparison is too small
        self.assertEqual(json.loads(self.reviews('month')[1][2])['total']['charts'], 5)
        links = [cmd for _, cmd in full.controls if cmd.startswith('makina 回忆卡 ')]
        self.assertLessEqual(len(links), 3)
        for command in links:
            self.assertEqual(full.text.count('「' + command + '」'), 1)

    async def test_month_revision_and_empty_month(self):
        w = self.room()
        w.now = stamp('2027-01-01T09:00:00')
        empty = await w.reply('makina 月报')
        self.assertIn('这个月没有新的练习记录', empty.text)
        self.assertNotIn('以前的', empty.text)
        self.assertIn('想敲的时候，挑一首喜欢的就好。', empty.text)
        self.practice_at(stamp('2026-12-31T22:00:00'), 2, delay=12 * 3600, high_score=830000)
        revised = await w.reply('makina 月报')
        self.assertIn('补记', revised.text)
        self.assertIn('不同谱面 1 张', revised.text)
        row = self.reviews('month')
        self.assertEqual((await w.reply('makina 月报')).text, revised.text)
        self.assertEqual(self.reviews('month'), row)
        # A January play in the same week moves nothing in December's review.
        self.practice_at(w.now + 60, 4, high_score=830000)
        self.assertEqual((await w.reply('makina 月报')).text, revised.text)
        self.assertEqual(self.reviews('month')[0][5], 2)

    async def test_older_month_available_without_assuming_any_opened_letters(self):
        w = self.room()
        w.now = stamp('2027-01-01T09:00:00')
        await w.reply('makina 月报')
        w.now = stamp('2027-02-01T09:00:00')
        empty = await w.reply('makina 月报')
        self.assertIn(('上一份', 'makina 月报 1'), empty.controls)
        self.assertIn('以前的月报', empty.text)
        self.assertNotIn('以前的回信', empty.text)

    async def test_representative_moments_link_to_their_memory_cards(self):
        w = self.room()
        w.practice(10, high_score=945000)
        self.passive()
        w.now = stamp('2027-01-05T10:00:00')
        month = await w.reply('makina 月报')
        number = self.sql('SELECT number FROM personal_memory WHERE chart=?', chart(10))[0][0]
        self.assertIn((f'回忆卡 {number}', f'makina 回忆卡 {number}'), month.controls)
        stored = json.loads(self.reviews('month')[0][2])['moments']
        self.assertEqual([(item['chart'], item['number']) for item in stored], [(chart(10), number)])
        self.assertIn(stored[0]['title'], month.text)


class ListTests(Correspondence):
    async def test_three_roles_fill_once_and_every_retry_converges(self):
        w = self.room()
        w.practice(10, high_score=898900)
        self.passive()
        before = self.frozen()
        empty = await w.reply('makina 清单')
        self.assertIn('这几首是候选，还没有加入清单', empty.text)
        self.assertEqual(self.numbers(), [])
        self.assertIn('排好了', (await w.reply('makina 加入清单 推荐')).text)
        arranged = self.numbers()
        self.assertGreaterEqual(len(arranged), 2)
        self.assertEqual(len({name for _, name in arranged}), len(arranged))
        for command in ('推荐', '热身', '挑战'):
            await w.reply('makina 加入清单 ' + command)
        self.assertEqual(self.numbers(), arranged)
        last = arranged[-1]
        for _ in range(2):
            self.assertIn('放到最前面', (await w.reply(f'makina 清单上移 {last[0]}')).text)
            self.assertEqual(self.numbers(), [last, *arranged[:-1]])
        for _ in range(2):
            await w.reply('makina 移出清单 1')
            self.assertEqual(self.numbers(), [row for row in [last, *arranged[:-1]] if row[0] != 1])
        self.assertIn('已经不在清单里', (await w.reply('makina 移出清单 1')).text)
        confirm = await w.reply('makina 清空清单')
        self.assertIn(('确认清空', 'makina 确认清空清单'), confirm.controls)
        self.assertTrue(self.numbers())
        for _ in range(2):
            self.assertIn('已经清空', (await w.reply('makina 确认清空清单')).text)
        self.assertEqual(self.numbers(), [])
        self.assertEqual(before, self.frozen())

    async def test_a_delivered_duplicate_message_is_not_handled_again(self):
        w = self.room()
        await w.reply(f'makina 加入清单 目标 {self.target(10)}', key='same')
        await w.reply('makina 确认清空清单', key='clear')
        self.assertIsNone(await w.reply(f'makina 加入清单 目标 {self.target(10)}', key='same'))
        self.assertEqual(self.numbers(), [])

    async def test_same_chart_cap_and_unknown_items(self):
        w = self.room(spare=True)
        songs = (1, 2, 3, 4, 5, 6, 7, 8)
        for song in songs:
            await w.reply(f'makina 加入清单 目标 {self.target(song)}')
        self.assertEqual([name for _, name in self.numbers()], [chart(song) for song in songs])
        self.assertIn('已经在清单里，编号 2', (await w.reply(f'makina 加入清单 目标 {self.target(2)}')).text)
        full = await w.reply(f'makina 加入清单 目标 {self.target(10)}')
        self.assertIn('清单已经有 8 项', full.text)
        self.assertEqual(len(self.numbers()), checklist.LIMIT)
        self.assertLessEqual(len(full.controls), 10)
        self.assertIn('没有找到这一项', (await w.reply('makina 加入清单 目标 999999')).text)
        self.assertIn('没有找到这一项', (await w.reply('makina 加入清单 回忆 5')).text)

    async def test_keep_unfinished_and_an_older_play_is_not_todays_result(self):
        w = self.room()
        for song in (10, 2):
            await w.reply(f'makina 加入清单 目标 {self.target(song)}')
        added = w.now
        self.practice_at(added - 600, 10, delay=900, high_score=898900)
        text = (await w.reply('makina 清单')).text
        self.assertEqual(text.count('加入清单后还没有新成绩'), 2)
        w.practice(2, high_score=945000)
        w.practice(10, high_score=899000)
        self.assertIn('makina 清单', self.hints())
        await w.reply('makina 清单')
        self.assertNotIn('makina 清单', self.hints())
        kept = await w.reply('makina 延续清单')
        self.assertIn('没完成的留到下次', kept.text)
        self.assertEqual(self.numbers(), [(1, chart(10))])
        self.assertIn('加入清单后还没有新成绩', kept.text)
        self.assertNotIn('失败', kept.text)
        rows = self.sql('SELECT * FROM practice_checklist')
        await w.reply('makina 延续清单')
        self.assertEqual(self.sql('SELECT * FROM practice_checklist'), rows)
        with w.fx.reader.grant(w.fx.actor) as grant, w.engine.ledger.snapshot() as conn:
            self.assertEqual(checklist.first_open(conn, grant, load_catalog(grant._songs)),
                             dict(number=1, chart=chart(10), role='challenge', target=self.target(10)))

    async def test_putting_a_finished_list_away_keeps_its_album_page(self):
        w = self.room()
        for song in (10, 2):
            await w.reply(f'makina 加入清单 目标 {self.target(song)}')

        def page():
            return self.sql("SELECT kind FROM growth_memory WHERE kind='checklist'")

        def act(command):
            with w.fx.reader.grant(w.fx.actor) as grant, w.engine.ledger.transaction() as conn:
                return checklist.act(conn, grant, parse(command), w.now)
        w.practice(2, high_score=945000)
        partial = await w.reply('makina 清单')
        self.assertNotIn('全部', partial.text)
        act('makina 延续清单')
        self.assertEqual((page(), self.numbers()), ([], [(1, chart(10))]))
        w.practice(10, high_score=900500)
        with patch('taiko_bot.makina.memories._product_nodes', return_value=()):  # settlement did not notice
            self.passive()
        self.assertEqual(page(), [])
        act('makina 确认清空清单')
        self.assertEqual(page(), [('checklist',)])

    async def test_memory_entry_and_account_isolation(self):
        w = self.room()
        with w.engine.ledger.transaction() as conn:
            conn.execute("INSERT INTO player VALUES('other',1,'x','x')")
            for player, number, song in ((w.fx.player, 3, 6), ('other', 4, 8)):
                conn.execute('INSERT INTO personal_memory(player,memory_key,number,kind,chart,sort_at,detail,recorded_at,'
                             "updated_at) VALUES(?,'k',?,'pb',?,1,'{}',1,1) ON CONFLICT(player,memory_key) DO NOTHING",
                             (player, number, chart(song)))
            conn.execute("INSERT INTO practice_target(id,player,goal_key,spec,status,started_at,baseline,created_at) "
                         "SELECT 7001,'other',goal_key,spec,status,started_at,baseline,created_at FROM practice_target "
                         'WHERE player=? LIMIT 1', (w.fx.player,))
            conn.execute("INSERT INTO practice_checklist VALUES('other',?,101,7001,'free','goal/7001',1)", (chart(12),))
            conn.execute("INSERT INTO makina_review(player,kind,start_at,end_at,basis,payload,created_at,updated_at) "
                         "VALUES('other','week',1,2,'x','{}',1,1)")
        self.assertIn('没有找到这一项', (await w.reply('makina 加入清单 回忆 4')).text)
        self.assertIn('没有找到这一项', (await w.reply('makina 加入清单 目标 7001')).text)
        self.assertIn('第一封信还没有写', (await w.reply('makina 回信')).text)
        self.assertIn('自由练习', (await w.reply('makina 加入清单 回忆 3')).text.replace('当前最佳 820,000 分', '自由练习'))
        self.assertEqual(self.numbers(), [(1, chart(6))])
        await w.reply('makina 确认清空清单')
        self.assertEqual(self.sql("SELECT player,chart FROM practice_checklist"), [('other', chart(12))])

    async def test_concurrent_adds_keep_distinct_numbers(self):
        w = self.room(spare=True)
        targets = [self.target(song) for song in (1, 2, 3, 4, 5, 6)]

        def add(number):
            with w.fx.reader.grant(w.fx.actor) as grant, w.engine.ledger.transaction() as conn:
                return checklist.act(conn, grant, parse(f'makina 加入清单 目标 {number}'), w.now)
        with ThreadPoolExecutor(6) as pool:
            codes = list(pool.map(add, targets * 2))
        self.assertEqual(sorted(code for code in codes if code.startswith('added')), [f'added/{n}' for n in range(1, 7)])
        self.assertEqual(sorted(number for number, _ in self.numbers()), [1, 2, 3, 4, 5, 6])

    def test_grammar(self):
        for text in ('makina 回信', 'makina 回信 3', 'makina 月报 2', 'makina 清单', 'makina 清空清单', 'makina 确认清空清单',
                     'makina 延续清单', 'makina 移出清单 2', 'makina 清单上移 2', 'makina 加入清单 目标 12',
                     'makina 加入清单 回忆 3', 'makina 加入清单 热身', 'makina 加入清单 推荐'):
            self.assertIn(parse(text).page_name, correspondence.PAGES, text)
        for text in ('makina 回信 0', 'makina 加入清单 目标', 'makina 移出清单', 'makina 加入清单 目标 1 2'):
            self.assertEqual(parse(text).page_name, '用法', text)


class Pictures(Correspondence):
    async def sample(self, slug, command):
        captured, original = [], Canvas.render

        def capture(canvas, height, *args, **kwargs):
            captured.append(canvas)
            return original(canvas, height, *args, **kwargs)
        reply = await self.w.reply(command)
        directory = Path(os.environ['QA_EVIDENCE_DIR']) / 'r2b-letters'
        with patch.object(Canvas, 'render', capture):
            save(reply, directory, slug)
        with Image.open(directory / (slug + '.png')) as image:
            self.assertEqual(image.width, WIDTH)
            self.assertLess(image.height, 3800)
        canvas = captured[0]
        check_visible('\n'.join(canvas.strings))
        self.assertLessEqual(len(reply.controls), 10)
        boxes = []
        for op in canvas.ops:
            if op[0] != 'text' or not op[3].strip():
                continue
            _, x, y, text, size, weight, _, anchor = op
            width = canvas.measure(text, size, weight)
            start = x - width if anchor == 'r' else x - width / 2 if anchor == 'm' else x
            self.assertGreaterEqual(start, 20, (slug, text))
            self.assertLessEqual(start + width, WIDTH - 20, (slug, text))
            self.assertFalse(text.endswith(('「', '《', '（')), (slug, text))
            self.assertFalse(text.startswith(('，', '。', '、', '？', '！', '》', '」')), (slug, text))
            for a, b, mid, scale, other in boxes:
                if abs(y - mid) < .42 * (size + scale):
                    self.assertLess(min(b, start + width) - max(a, start), 2, (slug, other, text))
            boxes.append((start, start + width, y, size, text))
        plain = reply.text.replace('\n', '')
        for text in canvas.strings:
            if len(text) > 6 and text != 'MY MAKINA' and not text.startswith('发'):
                self.assertIn(text.rstrip('…').strip(), plain, (slug, text))
        return reply

    async def test_samples(self):
        w = self.room(name='幽玄ノ乱 ～ 長い長い曲名のための合成サンプル ～ Extra Long Mix')
        await self.sample('00-unwritten', 'makina 回信')
        await self.sample('01-list-empty', 'makina 清单')
        w.practice(10, high_score=898900)
        self.passive()
        w.practice(2, high_score=945000)
        self.passive()
        w.practice(8, full_combo_cnt=1, best_score_rank=7, crown='gold')
        self.passive()
        self.next_week()
        await self.sample('02-letter', 'makina 回信')
        await self.sample('14-letter-share', 'makina 分享 回信 1')
        await self.sample('03-list', 'makina 加入清单 推荐')
        self.practice_at(week_start(w.now) - 3600, 6, delay=12 * 3600, high_score=850000)
        await self.sample('04-letter-late', 'makina 回信')
        w.practice(10, high_score=905000)
        await self.sample('05-list-feedback', 'makina 清单')
        w.fx.set_offered(self.w.rows[1]['song_no'], False)
        await w.reply(f'makina 加入清单 目标 {self.target(12)}')
        w.fx.set_offered(12, False)
        await self.sample('06-list-gone', 'makina 清单')
        await self.sample('07-list-clear', 'makina 清空清单')
        w.fx.set_offered(2, True)
        w.fx.set_offered(12, True)
        w.now = stamp('2027-01-04T10:00:00')
        await self.sample('08-month', 'makina 月报')
        self.next_week()
        self.next_week()
        await self.sample('09-letter-empty', 'makina 回信')
        w.now += 6 * WEEK
        await self.sample('15-letter-return', 'makina 回信')

    async def test_small_samples(self):
        w = self.room()
        w.practice(6)
        self.next_week()
        await self.sample('10-letter-single', 'makina 回信')
        w.now = stamp('2027-01-04T10:00:00')
        await self.sample('11-month-few', 'makina 月报')
        w.now = stamp('2027-02-03T10:00:00')
        await self.sample('12-month-empty', 'makina 月报')

    async def test_full_month_sample(self):
        w = self.room(spare=True)
        w.practice(2, 4, 6, 8, 10, 12, high_score=903000)
        self.passive()
        self.practice_at(stamp('2027-01-05T10:00:00'), 2, 4, 6, high_score=910000)
        await w.reply('makina 月报')
        self.practice_at(stamp('2027-01-13T10:00:00'), 2, 4, 14, 16, 18, high_score=921000)
        self.practice_at(stamp('2027-01-20T10:00:00'), 8, high_score=944000, full_combo_cnt=1, best_score_rank=7, crown='gold')
        self.practice_at(stamp('2027-01-29T10:00:00'), 2, 10, high_score=951000)
        w.now = stamp('2027-02-03T10:00:00')
        full = await self.sample('13-month-full', 'makina 月报')
        self.assertIn('上个月 6 张，这个月 8 张', full.text)
        self.assertIn('常回来的谱面', full.text)


if __name__ == '__main__':
    unittest.main()
