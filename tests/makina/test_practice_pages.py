"""Current recommendations, archival paging and facts remain separate after a play."""
import json
import os
import sqlite3
import tempfile
import unittest

from experience import World, iso
from taiko_bot.makina.qq import parse
from taiko_bot.makina.service import _prepare


class PracticePages(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR'])
        self.addCleanup(folder.cleanup)
        self.world = World(folder.name)
        self.reply('makina')

    def reply(self, command):
        world = self.world
        with world.fx.reader.grant(world.fx.actor) as grant:
            return _prepare(world.engine, grant, parse(command), world.now).reply

    def test_play_does_not_complete_pb_and_completion_survives_default_view(self):
        world = self.world
        world.now += 120
        for row in world.rows:
            if row['song_no'] in (2, 10):
                row.update(stage_cnt=row['stage_cnt'] + 1, update_datetime=iso(world.now-20))
                if row['song_no'] == 10:
                    row['high_score'] = 965000
        world.publish(world.now - 5)
        current = self.reply('makina 任务')
        first, second = current.card.panels[:2]
        self.assertIn('已游玩 · 尚未达成', first.body)
        self.assertIn('当前最佳 820,000', first.body)
        self.assertIn('回访练习', first.body)
        self.assertIn('已达成目标', second.body)
        self.assertIn('965,000', second.body)
        self.assertEqual(first.label, '')
        self.assertLessEqual(len(current.controls), 10)
        chart = self.reply(current.controls[0][1])
        self.assertIn('同谱目标', chart.card.subtitle)
        self.assertTrue(all(action.startswith('makina 详情') for _, action in chart.controls[:2]))
        records = self.reply('makina 本周练习记录')
        self.assertEqual(records.card.title, '本周练习记录')
        self.assertIn('已达成目标', records.text)
        self.assertNotIn('本周奖励机会', records.text)
        rewards = self.reply('makina 奖励')
        self.assertNotIn('本周奖励机会', rewards.text)
        self.assertIn('已达成目标', rewards.text)

    def test_previous_full_sheet_without_growth_context_keeps_original_goals(self):
        from taiko_bot.makina.held_progress import read
        world = self.world
        with world.fx.reader.grant(world.fx.actor) as grant:
            cards = grant.actions()
            batch, ids = cards[0]['batchId'], [a['actionId'] for a in cards]
            grant._batch.deliver(batch, ids, timestamp=iso(world.now), record_sheet=True)
            progress = read(grant, world.path, batch, ids, world.now)
            self.assertEqual(set(progress), set(ids))
            self.assertEqual(progress[ids[0]], dict(state='unknown', current=820000, met=False, score=820000,
                                                    reward='open'))
        current = self.reply('makina 任务')
        self.assertIn('900,000', current.text)
        self.assertIn('820,000', current.text)
        self.assertIn('继续练习', current.text)
        self.assertNotIn('暂时无法确认', current.text)
        self.assertFalse(any('详情 -' in cmd for _, cmd in current.controls))

    def test_hundred_old_goals_are_read_only_on_the_requested_archive_page(self):
        world = self.world
        with sqlite3.connect(world.path) as conn:
            spec, baseline, start = conn.execute('SELECT spec,baseline,started_at FROM practice_target LIMIT 1').fetchone()
            original = json.loads(spec)
            for index in range(120):
                # An archived spec lacks an assigned live action. It can still
                # show its original target but cannot assert new completion.
                item = dict(original, chart=f'song:{100+index//5}:course:4', action=None)
                status = 'accepted' if index == 119 else 'completed'
                conn.execute('INSERT INTO practice_target(player,goal_key,spec,status,started_at,baseline,created_at) '
                             'VALUES(?,?,?,?,?,?,?)', (world.fx.player, str(index), json.dumps(item), status, start,
                                                       baseline, start))
        current = self.reply('makina 任务')
        self.assertEqual(len(current.card.panels), 3)
        self.assertIn('共 9 张谱面', current.card.subtitle)
        archive = self.reply('makina 历史练习 2')
        self.assertEqual(len(archive.card.panels), 3)
        self.assertIn('共 24 张谱面', archive.card.subtitle)
        self.assertTrue(all('另有 2 个目标' in p.body for p in archive.card.panels))
        related = self.reply(archive.controls[0][1])
        self.assertEqual(len(related.card.panels), 3)
        more = self.reply(next(cmd for title, cmd in related.controls if title == '下一页'))
        self.assertEqual(len(more.card.panels), 2)
        pinned = self.reply('makina 长期关注')
        self.assertIn('共 1 张谱面', pinned.card.subtitle)
