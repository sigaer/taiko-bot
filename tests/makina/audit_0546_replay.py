"""Follow 0.54.5's exported logical edges on today's actual QQ wire.

Use a clean checkout of the old release to produce --baseline via
experience_r2c.py --review --audit. Only synthetic Studio inputs are accepted.
The reported command is observed after resolution, never supplied to the service.
"""
import argparse
import asyncio
import json
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

from experience_buttons import Channel, selected
from experience_r2c import _isolated
from experience_r2c_capture import _inspect
from experience_r2c_routes import ACTORS
from experience_r2c_world import prepare
from qq_roundtrip import assert_public
from taiko_bot.makina import quick_actions, service
from taiko_bot.makina.card_choices import requires_reply
from taiko_bot.makina.interaction import EXTERNAL
from taiko_bot.makina.presentation.canvas import Canvas
from taiko_bot.makina.qq import parse
from test_hotfix_0521 import packet

UPSTREAM = EXTERNAL | {'makina 更新并结算', 'makina 换一批'}
MENUS = {'makina ' + name for name in (
    '更多', '挑首歌', '羁绊故事', '回忆相册', '收藏菜单', '成长菜单', '练习菜单', '往来菜单')}


def target(command):
    return 'makina 主页' if command == 'makina' else command


def find(reply, buttons, edge):
    action = target(edge['command'])
    for label, wire in buttons:
        if wire == action:
            return label, wire
    for label, command in reply.controls:
        if command == action:
            try:
                return selected(buttons, label, command)
            except AssertionError:
                if label in dict(buttons):
                    raise
    return None


def destinations(action):
    arg = action.removeprefix('makina ')
    if arg.startswith(('故事', '羁绊', '成长礼物', '称呼')):
        yield ('羁绊故事', '故事')
    if arg.startswith(('加入清单', '适用目标', '自主练习', '偏好')):
        yield ('挑首歌', '自主练习', *(f'自主练习 {n}' for n in range(2, 9)))
    if arg.startswith(('个人回忆', '回忆卡', '回信', '季度', '月报', '周年')):
        yield ('回忆相册', '个人回忆')
        yield ('更多', '回忆相册', '个人回忆')
    from taiko_bot.makina.quick_actions import MENUS as folders
    for menu, choices in folders.items():
        if arg in choices:
            yield ('更多', menu)
            yield (menu,)
    yield ('更多',)
    yield ('主页',)


def verify_target(expected, actual, wire):
    if expected in ('makina 帮助', 'makina 用法'):
        assert not actual and expected == wire
        return
    wanted = parse(expected)
    if '查看已加入的' in wire:
        assert actual.page_name == '清单' and wanted.verb == 'r2.list_add'
    elif wanted.page_name in ('试穿', '试戴') or wanted.verb == 'quote' and actual.public_preview:
        assert actual.page_name in ('试穿', '试戴') and actual.number == wanted.number
    else:
        assert (actual.page_name, actual.verb, actual.number, actual.page, actual.preference) == (
            wanted.page_name, wanted.verb, wanted.number, wanted.page, wanted.preference), (expected, actual.page_name, wire)


class Walk:
    def __init__(self, room, old, args):
        self.room, self.old, self.args = room, old, args
        self.channel = room.channel = Channel(args.channel)
        self.plain = args.channel == 'onebot'
        self.pages, self.menus, self.sweep = {}, {}, []
        self.forward = {b['to'] for page in old.values() for b in page['buttons'] if b['to'].isdigit()}

    async def ask(self, wire):
        prepared = []
        original = service._prepare

        def record(engine, grant, command, *args):
            prepared.append(command)
            return original(engine, grant, command, *args)

        missing = []
        original_choices = quick_actions._choices

        def choices(cmd, reply, basis):
            options = list(quick_actions._unique(quick_actions._links(cmd, reply, basis)))
            rows = original_choices(cmd, reply, basis)
            if len(options) > quick_actions.LIMIT:
                missing.extend(text for _, text in options if text not in {t for _, t, _ in rows}
                               and not text.startswith(('makina 试穿 ', 'makina 试戴 ', 'makina 商品 ')))
            return rows

        with patch.object(service, '_prepare', record), patch.object(quick_actions, '_choices', choices):
            reply = await self.room.say(wire)
        assert reply.text.strip() and not reply.caption
        assert_public(reply.text)
        if self.plain:
            assert not self.channel.buttons
            assert_public(self.channel.body)
        else:
            assert self.channel.buttons and len(self.channel.buttons) <= 10, (wire, reply.text[:70])
            assert not any(t in reply.text for t in ('按钮已失效', '没有执行', '未能核对原卡')), wire
            assert bool(getattr(wire, 'reference', '')) == requires_reply(wire)
        self.resolved = prepared[-1] if prepared else None
        self.missing = missing
        return reply

    async def inspect(self, key, reply):
        text = reply.text
        buttons = list(self.channel.buttons)
        page = dict(keys=buttons, missing=self.missing, headline=' · '.join(text.replace('\n\n', '\n').splitlines()[:2])[:95],
                    image=bool(reply.card), totals=self.room.totals())
        if self.plain:
            page['body'] = self.channel.body
            return page
        if self.args.images and reply.card:
            render = Canvas.render

            def draw(canvas, height, *args, **kwargs):
                _inspect(key, canvas, height)
                return render(canvas, height, *args, **kwargs)

            with patch.object(Canvas, 'render', draw):
                data, ink = await packet(self.room, reply, self.args.channel, None)
            assert data['format'] == 'image' and ink and '发送指令' not in ink, key
            assert_public(ink)
            keys = [(b['render_data']['label'], b['action']['data']) for row in data['keyboard']['content']['rows']
                    for b in row['buttons']]
            assert keys == buttons
            page['size'] = data['size']
        if self.args.sweep:
            for position, (label, wire) in enumerate(buttons, 1):
                with self.room.branch():
                    result = await self.follow(key, label, wire)
                self.sweep.append([key, position, label, wire, result])
            self.channel.buttons = buttons
        return page

    async def follow(self, key, label, wire):
        if wire in UPSTREAM:
            return '独立上游入口'
        reply = await self.ask(wire)
        assert '进度待更新' not in reply.text, (key, label, wire)
        resolved = self.resolved
        if resolved and resolved.public_preview:
            from taiko_bot.makina.public_preview import PUBLIC
            name = PUBLIC[wire.split(' ', 2)[-1]].name
            assert reply.card and name in reply.text, (key, wire, reply.text[:70])
        if resolved and resolved.page_name == '主页':
            assert wire == 'makina 主页'
        if wire in MENUS and wire not in self.menus:
            self.menus[wire] = None
            self.menus[wire] = await self.inspect(wire, reply)
        return reply.text.splitlines()[0][:50]

    async def locate(self, source, edge, keys):
        if self.plain:
            return [], edge['label'], edge['command']
        if found := find(source, keys, edge):
            return [], *found
        for menus in destinations(edge['command']):
            board, path = keys, []
            with self.room.branch():
                for name in menus:
                    cmd = 'makina ' + name
                    if cmd not in {wire for _, wire in board}:
                        break
                    path.append(cmd)
                    menu = await self.ask(cmd)
                    board = self.channel.buttons
                    if found := find(menu, board, edge):
                        return path, *found
        raise AssertionError((edge['command'], keys))

    async def visit(self, key, wire, *, via=()):
        for command in via:
            await self.ask(command)
        if via:
            # The probe branch found a route. Use this run's actual delivery, never its discarded index.
            wire, = [current for _, current in self.channel.buttons if current == wire]
        src = self.old[key]
        reply = await self.ask(wire)
        if '进度待更新' in reply.text:
            assert not via and not src['parent'], (key, wire)
            await self.ask(dict(self.channel.buttons)['更新进度'])
            reply = await self.ask(wire)
        if not self.plain and (src['parent'] or key in self.forward or getattr(wire, 'reference', '')):
            verify_target(src['command'], self.resolved, wire)
        page = self.pages[key] = await self.inspect(key, reply)
        page.update(pressed=wire, links=[], external=[])
        for field, old in src['totals'].items():
            if field != 'visits':
                assert page['totals'][field] == old, (key, wire, field, page['totals'][field], old)
        for _, external, _ in src['external']:
            action = 'makina 更新并结算' if src['command'] == 'makina' else external
            if not self.plain:
                assert action in {w for _, w in page['keys']}, (key, action, page['keys'])
            page['external'].append(action)
        next_click = None
        for edge in src['buttons']:
            route, shown, press = await self.locate(reply, edge, page['keys'])
            page['links'].append(dict(label=shown, path=route + [press]))
            if edge['to'].isdigit():
                next_click = route, press
            else:
                with self.room.branch():
                    await self.visit(edge['to'], press, via=route)
        return next_click

    async def play(self, actor):
        pending = None
        for n, step in enumerate(actor.route, 1):
            key = str(n)
            step.apply(self.room)
            via, wire = pending or ([], await self.room.start_step(self.old[key]['command']))
            pending = await self.visit(key, wire, via=via)
        assert self.old.keys() == self.pages.keys()
        return dict(pages=self.pages, menus=self.menus, sweep=self.sweep)


async def run(args):
    assert 'TAIKO_DA2_RUN_ID' not in os.environ
    sys.addaudithook(_isolated)
    source = {s['id']: s['pages'] for s in json.loads(args.baseline.read_text())}
    args.out.mkdir(parents=True, exist_ok=True)
    for actor in ACTORS:
        if args.only and actor.slug != args.only:
            continue
        with tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR']) as root:
            room = await prepare(root, actor)
            result = await Walk(room, source[actor.slug], args).play(actor)
            print(actor.slug, len(result['pages']), len(result['sweep']), flush=True)
            (args.out / f'{actor.slug}.json').write_text(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--baseline', required=True, type=Path)
    parser.add_argument('--out', required=True, type=Path)
    parser.add_argument('--only')
    parser.add_argument('--sweep', action='store_true')
    parser.add_argument('--images', action='store_true')
    parser.add_argument('--channel', choices=['group', 'c2c', 'onebot'], required=True)
    asyncio.run(run(parser.parse_args()))
