"""The owner must be able to try both choices from one state and recognise assets after a repeated view."""
import asyncio
from copy import deepcopy
import csv
import json
import os
from pathlib import Path
import tempfile
import unittest

from experience_r2c_capture import Capture, Pictures, export, validate
from experience_r2c_routes import ACTORS
from experience_r2c_world import prepare
from PIL import Image


def _find(key):
    return next(actor for actor in ACTORS if actor.slug == key)


async def _scene(key):
    with tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR']) as root:
        actor = _find(key)
        room = await prepare(root, actor)
        return await Capture(room, actor, lambda *args: {}).walk()


def _route(scene):
    return {p['title']: p for p in scene['pages'].values() if not p['parent']}


def _totals(page):
    return {name: n for name, n in page['totals'].items() if name != 'visits'}


class Offline(unittest.TestCase):
    def test_every_account_and_command_can_be_reached(self):
        self.assertEqual({a.slug for a in ACTORS},
                         {'mixed', 'new', 'legacy', 'solo', 'slow', 'shop', 'stuck', 'return', 'max', 'year'})
        self.assertEqual(len(ACTORS), len({a.name for a in ACTORS}))
        self.assertTrue(all(len(a.route) >= 2 for a in ACTORS))

    def test_both_weekly_choices_previous_and_share_have_distinct_real_replies(self):
        scene = asyncio.run(_scene('mixed'))
        pages = scene['pages']

        def links(key):
            return {button['label']: button['to'] for button in pages[key]['buttons']}
        direct = links('1')
        self.assertTrue({'加入第 1 首', '加入第 2 首', '上一封', '分享这一周'} <= direct.keys())
        self.assertNotEqual(direct['加入第 1 首'], direct['加入第 2 首'])
        for label, kind in (('加入第 1 首', '目标'), ('加入第 2 首', '自主')):
            page = pages[direct[label]]
            self.assertTrue(page['command'].startswith(f'makina 加入清单 {kind} '))
            self.assertEqual(page['totals']['checklist'], 1)
        self.assertNotEqual(pages['1']['text'], pages[direct['上一封']]['text'])
        share = links(direct['分享这一周'])
        self.assertIn('这次不分享', pages[share['取消分享']]['text'])
        self.assertIn('这一周的练习', pages[share['确认分享']]['text'])
        self.assertNotIn(_find('mixed').alias, pages[share['确认分享']]['text'])
        route = _route(scene)
        self.assertEqual(route['加入自主练习']['totals']['checklist'], 2)
        regular, again, gold = (route[title]['totals'] for title in ('达到普通目标', '再打一局', '从普通升到金合格'))
        self.assertEqual([regular['slots'], again['slots'], gold['slots']], [2, 2, 2])
        self.assertEqual(again['rewards'], regular['rewards'])
        self.assertGreater(gold['exp'], again['exp'])
        self.assertEqual(_totals(route['重复结算']), _totals(route['从普通升到金合格']))
        self.assertEqual(route['整理下次清单']['totals']['checklist'], 0)
        broken = deepcopy(scene)
        del broken['pages'][direct['加入第 2 首']]
        with self.assertRaises(ValueError):
            validate(broken)

    def test_self_selected_only_to_first_anniversary_and_safe_export(self):
        scene = asyncio.run(_scene('solo'))
        route = _route(scene)
        self.assertEqual(route['建立成绩起点']['totals']['rewards'], 0)
        self.assertTrue(all(p['totals']['targets'] == 0 for p in scene['pages'].values()))
        self.assertEqual(route['放进下次清单']['totals']['checklist'], 1)
        self.assertEqual(_totals(route['同谱进步']), _totals(route['再次查看']))
        self.assertEqual(route['放进收藏']['totals']['favorites'], 1)
        self.assertEqual(route['移出收藏']['totals']['favorites'], 0)
        self.assertEqual(route['跨周回访']['totals']['bond'], 1)
        for title in ('跨周回访', '共同经历', '每月回顾', '第一章纪念卡', '周年信'):
            self.assertIn('逆风纸飞机', route[title]['text'], title)
        self.assertIn('1 周年', route['周年信']['text'])
        marker = '</script><img src=x onerror="throw 1">'
        scene['pages']['1']['text'] = marker
        with tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR']) as folder:
            path = export([scene], Path(folder))
            html = path.read_text(encoding='utf-8')
            self.assertNotIn(marker, html)
            data = html.partition('id="data">')[2].partition('</script>')[0]
            self.assertEqual(json.loads(data)[0]['pages']['1']['text'], marker)
            with path.with_name('screens.tsv').open(encoding='utf-8') as table:
                rows = list(csv.DictReader(table, delimiter='\t'))
            self.assertEqual(len(rows), len(scene['pages']))
            self.assertEqual(rows[0]['页面'], 'index.html#solo/1')

    def test_cap_and_later_keepsake_then_real_trade_and_annual_share(self):
        route = _route(asyncio.run(_scene('shop')))
        full, extra = (route[title]['totals'] for title in ('用满十二张名额', '第十三张全连'))
        self.assertEqual((full['growth'], full['slots']), (100, 12))
        for field in ('growth', 'exp', 'sand', 'rewards', 'slots'):
            self.assertEqual(extra[field], full[field])
        self.assertGreater(extra['memories'], full['memories'])
        self.assertEqual(route['收藏回忆']['totals']['favorites'], 1)
        self.assertEqual(route['核对下次清单']['totals']['checklist'], 1)
        before = route['核对价格']['totals']['sand']
        self.assertEqual(route['设为收藏目标']['totals']['sand'], before)
        for title in ('确认兑换', '装备新配色', '卸下配色', '取消分享'):
            self.assertEqual(route[title]['totals']['purchases'], 1)
            self.assertEqual(route[title]['totals']['sand'], before - 180)
        self.assertIn('已卸下配色', route['卸下配色']['text'])
        self.assertIn('这次不分享', route['取消分享']['text'])

    def test_last_album_page_with_one_entry_renders_a_real_picture(self):
        async def last_page(root):
            room = await prepare(root, _find('legacy'))
            await room.say('makina')
            room.play((9,), 892_000)
            await room.say('makina 结算')
            room.play((9,), perfect=True)
            await room.say('makina 结算')
            return await room.say('makina 回忆 2')
        with tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR']) as root:
            reply = asyncio.run(last_page(root))
            self.assertEqual(len(reply.screen.collection.memories), 5)
            self.assertIn('第 2/2 页', reply.text)
            image = Pictures(Path(root) / 'images')(reply, 'legacy/回忆 2')
            with Image.open(Path(root) / image['image']) as result:
                self.assertEqual(result.width, 1040)
                result.load()
