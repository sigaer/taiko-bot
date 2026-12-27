"""A year letter follows the player's actual practice dates in both private and shared views."""
from dataclasses import replace
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from experience_r2c_capture import Pictures
from experience_r2c_routes import ACTORS
from experience_r2c_world import Studio, TITLES, prepare
from taiko_bot.makina import anniversary_moments, chapter_evidence, chapters
from taiko_bot.makina.presentation.canvas import Canvas


class Anniversary(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR'])
        self.addCleanup(scratch.cleanup)
        self.root = scratch.name

    def picture(self, pictures, page, name, sensitive=()):
        painted, original = [], Canvas.render

        def capture(canvas, *args, **kwargs):
            painted.extend(canvas.strings)
            return original(canvas, *args, **kwargs)

        with patch.object(Canvas, 'render', capture):
            self.assertEqual(pictures(page, name, sensitive)['width'], 1040)
        return ''.join(''.join(painted).split())

    async def review(self, plays, *, legacy=False):
        room = Studio(self.root, '合成鼓手')
        await room.say('makina')
        for day, songs, score in plays:
            if day:
                room.day(day)
            room.play(songs, score)
            await room.say('makina 结算')
        room.day(366)
        if legacy:
            # Write the prior v1 payload with its real (pre-release) ranking and receipt checks.
            def old(*args, **kwargs):
                return chapter_evidence.summarize(*args, **dict(kwargs, annual=False))

            with patch.object(chapters, 'summarize', side_effect=old):
                return room, await room.say('makina 周年')
        return room, await room.say('makina 周年')

    async def test_year_route(self):
        actor = next(a for a in ACTORS if a.slug == 'year')
        room = await prepare(self.root, actor)
        await room.say('makina')
        letter = await room.say('makina 周年')
        preview = await room.say('makina 分享 周年')
        shared = await room.say('makina 确认分享')
        again = await room.say('makina 周年')
        rows = letter.screen.feature.moments
        self.assertEqual([(r.date, r.chart.name) for r in rows],
                         [('2026.12.28', TITLES[6]), ('2027.06.14', TITLES[10]), ('2027.11.29', TITLES[12])])
        self.assertEqual(rows, again.screen.feature.moments)
        self.assertEqual(letter.controls[0], ('成长对照', 'makina 成长对照'))
        self.assertEqual(rows[0].number, 1)
        self.assertEqual(preview.screen.feature.card, shared.screen.feature.card)
        self.assertEqual(tuple(replace(row, number=None) for row in rows), shared.screen.feature.card.moments)
        self.assertEqual(letter.screen.feature.strides, shared.screen.feature.card.strides)
        pictures = Pictures(Path(os.environ['QA_EVIDENCE_DIR']) / 'year' / 'images')
        for name, page in (('year/2', letter), ('year/3', preview), ('year/confirm', shared)):
            private = () if page is letter else (actor.alias, '小夏', '回忆卡 1', '第一次翻开这里')
            self.assertIn('13 周留下了练习记录，一共 39 条', page.text)
            self.assertIn('有 3 张谱面刷新了个人最佳', page.text)
            self.assertFalse(any(word in page.text for word in private))
            painted = self.picture(pictures, page, name, private)
            for row, score in zip(rows, ('820,000 → 831,000', '841,000 → 843,000', '853,000 → 855,000')):
                for fact in (row.date, row.chart.name, score):
                    self.assertIn(fact, page.text)
                    self.assertIn(''.join(fact.split()), painted)

    async def test_a_later_gold_and_an_independent_long_title_fc_have_their_own_dates(self):
        room = Studio(self.root, '合成鼓手')
        await room.say('makina')
        room.sheet()
        room.play((10,), 900000)
        await room.say('makina 结算')
        room.day(2)
        room.play((10,), 940000)
        await room.say('makina 结算')
        room.day(7)
        room.play((11,), 962000, combo=True)
        await room.say('makina 结算')
        room.day(366)
        reply = await room.say('makina 周年')
        rows = reply.screen.feature.moments
        self.assertEqual([row.date for row in rows], ['2026.12.28', '2026.12.30', '2027.01.04'])
        self.assertNotIn('金合格', rows[0].result)
        self.assertIn('金合格', rows[1].result)
        self.assertIn('获得全连皇冠', rows[2].result)
        pictures = Pictures(Path(os.environ['QA_EVIDENCE_DIR']) / 'year-fc' / 'images')
        painted = self.picture(pictures, reply, 'annual fc')
        for fact in ('获得全连皇冠', '金合格', '900,000 → 940,000', TITLES[10]):
            self.assertIn(fact, reply.text)
            self.assertIn(''.join(fact.split()), painted)

    async def test_original_archive_keeps_its_delivered_selection(self):
        room, original = await self.review(((0, (7, 11, 13), 890000), (112, (7,), 891000), (225, (13,), 892000)),
                                           legacy=True)
        self.assertEqual([item.date for item in original.screen.feature.moments], ['2026.12.28'] * 3)
        with patch.object(anniversary_moments, 'select', wraps=anniversary_moments.select) as select:
            current = await room.say('makina 周年')
            share = await room.say('makina 分享 周年')
            select.assert_not_called()
        self.assertEqual(current.text, original.text.partition('\n本次收获\n')[0])
        self.assertEqual(current.screen.feature.moments, original.screen.feature.moments)
        self.assertEqual([item.date for item in share.screen.feature.card.moments], ['2026.12.28'] * 3)

    async def test_one_day_is_one_example_even_when_three_songs_improve(self):
        _, letter = await self.review(((0, (7, 11, 13), 890000),))
        self.assertEqual([item.date for item in letter.screen.feature.moments], ['2026.12.28'])
        self.assertIn('这一年留下了 3 条练习记录', letter.text)
        self.assertEqual(len(letter.screen.feature.strides), 2)

    async def test_one_song_can_show_a_real_sequence_even_with_a_quiet_end_of_year(self):
        _, letter = await self.review(((0, (7,), 841000), (45, (7,), 848000), (90, (7,), 855000)))
        self.assertEqual([item.date for item in letter.screen.feature.moments],
                         ['2026.12.28', '2027.02.11', '2027.03.28'])

    async def test_two_plays_without_a_best_do_not_create_three_breakthroughs(self):
        _, letter = await self.review(((0, (7,), 0), (45, (13,), 0)))
        self.assertEqual([item.date for item in letter.screen.feature.moments], ['2026.12.28', '2027.02.11'])
        self.assertNotIn('个人最佳', letter.text)
        self.assertFalse(letter.screen.feature.strides)

    async def test_late_choice_leaves_a_distinct_song_for_the_middle_when_possible(self):
        _, letter = await self.review(((0, (7,), 841000), (45, (13,), 848000), (90, (11, 13), 855000)))
        self.assertEqual([item.chart.name for item in letter.screen.feature.moments], [TITLES[6], TITLES[12], TITLES[10]])
