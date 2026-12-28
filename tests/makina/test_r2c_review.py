"""The owner must be able to try both choices from one state and recognise assets after a repeated view."""
import asyncio
from copy import deepcopy
import csv
import json
import os
from pathlib import Path
import tempfile
import unittest

from experience import iso
from experience_r2c_capture import Capture, Pictures, export, validate
from experience_r2c_routes import ACTORS
from experience_r2c_world import Studio, prepare
from PIL import Image


def _find(key):
    return next(actor for actor in ACTORS if actor.slug == key)


async def _scene(key):
    with tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR']) as root:
        actor = _find(key)
        room = await prepare(root, actor)
        return await Capture(room, actor, lambda *args: {}).walk()


async def _journey(key):
    """Replay the main steps without redrawing the alternative branches."""
    with tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR']) as root:
        actor = _find(key)
        room = await prepare(root, actor)
        reply, pages = None, {}
        for step in actor.route:
            command = step.resolve(reply)
            step.apply(room)
            reply = await room.say(command)
            pages[step.title] = dict(text=reply.text, **room.totals())
        return pages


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
        own = route['练自己选的歌']['text']
        self.assertIn('羁绊到 2 级', own)
        self.assertIn('自主练习 · 个人最佳 832,500 → 836,000 分', own)
        self.assertLess(own.index('逆风纸飞机'), own.index('推荐目标 · 适当'))
        plain = route['再打一局']['text']
        self.assertIn('青空快车', plain)
        self.assertIn('记下一次练习', plain)
        self.assertNotIn('410 分', plain.split('推荐目标 · 适当')[0])
        self.assertNotIn('832,500 → 836,000', route['重复结算']['text'])
        regular, again, gold = (route[title]['totals'] for title in ('达到普通目标', '再打一局', '从普通升到金合格'))
        self.assertEqual([regular['slots'], again['slots'], gold['slots']], [2, 2, 2])
        self.assertEqual(again['rewards'], regular['rewards'])
        self.assertGreater(gold['exp'], again['exp'])
        self.assertEqual(_totals(route['重复结算']), _totals(route['从普通升到金合格']))
        self.assertEqual(route['整理练习清单']['totals']['checklist'], 0)
        upgraded = route['核对后来的金合格']
        self.assertEqual(upgraded['totals']['memories'], regular['memories'])
        achievement, notes = upgraded['text'].split('备注', 1)
        self.assertIn('挑战目标「900,000 分」达成', achievement)
        self.assertNotIn('940,000', achievement)
        self.assertIn('后来升为金合格', notes)
        self.assertIn('940,000 分', notes)
        broken = deepcopy(scene)
        del broken['pages'][direct['加入第 2 首']]
        with self.assertRaises(ValueError):
            validate(broken)

    def test_self_selected_only_to_first_anniversary_and_safe_export(self):
        scene = asyncio.run(_scene('solo'))
        route = _route(scene)
        self.assertEqual(route['建立成绩起点']['totals']['rewards'], 0)
        def open_page(parent, command):
            button, = [b for b in scene['pages'][parent]['buttons'] if b['command'] == command]
            return button['to']
        album_menu = open_page('1', 'makina 回忆相册')
        album = scene['pages'][open_page(album_menu, 'makina 个人回忆')]
        picker = open_page('2', 'makina 挑首歌')
        self.assertIn('自主练习', scene['pages'][open_page(picker, 'makina 自主练习')]['text'])
        self.assertIn('共 0 张', album['text'])
        practice = next(button for button in album['buttons'] if button['command'] == 'makina 自主练习')
        self.assertIn('自主练习', scene['pages'][practice['to']]['text'])
        self.assertEqual(scene['pages'][practice['to']]['totals']['plays'], 0)
        self.assertTrue(all(p['totals']['targets'] == 0 for p in scene['pages'].values()))
        self.assertEqual(route['放进练习清单']['totals']['checklist'], 1)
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
        self.assertEqual(route['核对练习清单']['totals']['checklist'], 1)
        before = route['核对价格']['totals']['sand']
        self.assertEqual(route['设为收藏目标']['totals']['sand'], before)
        for title in ('确认兑换', '装备新配色', '卸下配色', '取消分享'):
            self.assertEqual(route[title]['totals']['purchases'], 1)
            self.assertEqual(route[title]['totals']['sand'], before - 180)
        self.assertIn('已卸下配色', route['卸下配色']['text'])
        self.assertIn('这次不分享', route['取消分享']['text'])

    def test_a_first_clear_and_a_veterans_first_new_perfect(self):
        new = asyncio.run(_journey('new'))
        self.assertEqual(new['第一次见面']['plays'], 0)
        self.assertIn('初次游玩 · 获得通关皇冠', new['第一次通关']['text'])
        self.assertEqual(new['第一份成长']['slots'], 1)
        old = asyncio.run(_journey('legacy'))
        self.assertIn('140 张', old['保留历史起点']['text'])
        self.assertEqual(old['核对本周成长']['rewards'], 0)
        self.assertIn('获得全良皇冠', old['这首第一次全良']['text'])
        self.assertEqual((old['对照两次进步']['plays'], old['对照两次进步']['slots']), (2, 1))
        self.assertTrue(all(not row['targets'] for row in (*new.values(), *old.values())))

    def test_a_first_open_can_already_include_a_new_play(self):
        with tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR']) as root:
            room = Studio(root, '合成初见', known=0)
            room.sheet()
            room.now += 120
            room.row(13).update(high_score=310000, best_score_rank=0, stage_cnt=1, clear_cnt=0,
                                crown='none', update_datetime=iso(room.now - 5))
            room.publish(room.now - 1)
            reply = asyncio.run(room.say('makina'))
            self.assertIn('自主练习 · 初次游玩', reply.text)
            self.assertNotIn('获得通关皇冠', reply.text)
            self.assertIn('你好，我是真希奈', reply.screen.companion.reaction)
            self.assertNotRegex(reply.screen.companion.reaction, r'先挑一首|第一首|先敲')
            self.assertEqual((room.totals()['plays'], room.totals()['slots']), (1, 1))

    def test_weekend_gaps_stalled_practice_and_returning_to_a_long_goal(self):
        slow = asyncio.run(_journey('slow'))
        self.assertEqual((slow['已入账的羁绊']['bond'], slow['翻过空白的一周']['plays']), (1, 1))
        self.assertEqual(slow['又一个周末']['plays'], 2)
        stuck = asyncio.run(_journey('stuck'))
        self.assertEqual((stuck['没有刷新最佳']['plays'], stuck['没有刷新最佳']['slots']), (7, 1))
        self.assertNotIn('个人最佳', stuck['没有刷新最佳']['text'])
        self.assertIn('青空快车', stuck['下一封周信']['text'])
        self.assertIn('查看明细', stuck['没有刷新最佳']['text'])
        self.assertIn('挑战目标达成', stuck['终于过线']['text'])
        self.assertEqual(stuck['刷新最佳并全连']['slots'], 1)
        for field in ('exp', 'sand'):
            self.assertEqual(stuck['终于过线'][field] - stuck['下一封周信'][field], 22)
            self.assertEqual(stuck['刷新最佳并全连'][field] - stuck['终于过线'][field], 8)
        detail = stuck['两次突破分开看']['text']
        self.assertIn('全连', detail)
        self.assertIn('金合格', detail)
        self.assertIn('898,800 → 901,200', detail)
        self.assertIn('901,200 → 951,000', detail)
        self.assertGreater(stuck['下一封周信']['bond'], stuck['换一首也可以']['bond'])
        back = asyncio.run(_journey('return'))
        self.assertIn('距上次打开 46 天', back['再次打开']['text'])
        self.assertIn('至少隔了 47 天', back['回来后的第一首']['text'])

    def test_old_themes_remain_available_after_reaching_the_level_cap(self):
        route = asyncio.run(_journey('max'))
        self.assertEqual(route['满级主页']['level'], 30)
        self.assertIn('羁绊 10 级', route['最后的羁绊阶段']['text'])
        self.assertIn('20/20', route['查看所有礼物']['text'])
        self.assertEqual(route['试穿旧季服装']['sand'] - route['换上服装']['sand'], 900)
        self.assertEqual(route['满级后的练习']['purchases'], 1)
        self.assertEqual(route['满级后的练习']['slots'], 1)
        self.assertTrue(all(not row['targets'] for row in route.values()))

    def test_anniversary_shares_neither_name_nor_visit_details(self):
        route = asyncio.run(_journey('year'))
        self.assertEqual(route['一周年的信']['plays'], 39)
        self.assertIn('13 周留下了练习记录', route['一周年的信']['text'])
        self.assertIn('这次不分享', route['取消分享']['text'])
        for step in ('预览周年卡', '确认生成分享图', '生成匿名卡'):
            for private in (_find('year').alias, '小夏', '第一次翻开这里', '回忆类页面'):
                self.assertNotIn(private, route[step]['text'])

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
