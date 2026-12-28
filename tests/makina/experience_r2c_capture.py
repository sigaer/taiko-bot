"""Record the real buttons at each turn. An identical command on two turns need not have the same outcome."""
from base64 import b64encode
from hashlib import sha256
from io import BytesIO
import csv
import json
from pathlib import Path
import re
from unittest.mock import patch

from PIL import Image
from qq_roundtrip import assert_public
from taiko_bot.makina.presentation.canvas import Canvas, WIDTH
from taiko_bot.makina.presentation.image import available_font, render_text_image
from taiko_bot.makina.presentation.safety import check_visible
from taiko_bot.makina.qq import parse
from taiko_bot.makina.interaction import plan
from taiko_bot.runtime.player.makina_keyboard import build_keyboard

EXTERNAL = {
    'makina 更新并结算': '需要连接绑定的成绩来源。此处展示合成成绩的结算结果。',
    '更新hiroba': '需要在线更新成绩。路线中使用合成成绩重放。',
    'taikoupdate': '需要在线更新成绩。路线中使用合成成绩重放。',
    '推荐歌曲': '需要在线生成推荐。这里保留已送达的合成目标。',
    '推荐歌曲 换一批': '需要在线换一批推荐。',
}


def _inspect(key, canvas, height):
    """Check the text that reached the painting layer, including sections missing from a fallback transcript."""
    check_visible('\n'.join(canvas.strings))
    assert_public('\n'.join(canvas.strings))
    boxes = []
    for op in canvas.ops:
        if op[0] in ('rect', 'ellipse') and (op[3] <= op[1] or op[4] <= op[2]):
            raise ValueError(f'{key} 图形缺少宽度或高度 {op}')
        if op[0] != 'text':
            continue
        _, x, y, text, size, weight, _, anchor = op
        if not text.strip():
            continue
        width = canvas.measure(text, size, weight)
        start = x - width * {'l': 0, 'm': .5, 'r': 1}[anchor]
        if start < 0 or start + width > WIDTH or y < size * .5 or y + size * .5 > height:
            raise ValueError(f'{key} 文字超出图面 {text!r}')
        for left, right, mid, scale, word in boxes:
            if abs(y - mid) < .42 * (size + scale) and min(right, start + width) - max(left, start) >= 2:
                raise ValueError(f'{key} 文字相交 {word!r} {text!r}')
        boxes.append((start, start + width, y, size, text))


class Pictures:
    def __init__(self, folder):
        self.folder = folder
        folder.mkdir(parents=True, exist_ok=True)
        self.font = available_font('/unused')
        self.drawn = {}

    def __call__(self, reply, key, sensitive=()):
        if not reply.card:
            return {}
        original = Canvas.render

        def check(canvas, height, *args, **kwargs):
            _inspect(key, canvas, height)
            for name in sensitive:
                if name and name in ''.join(canvas.strings):
                    raise ValueError(f'{key} 分享图带有玩家信息')
            return original(canvas, height, *args, **kwargs)
        with patch.object(Canvas, 'render', check):
            png = render_text_image(reply, self.font).getvalue()
        digest = sha256(png).hexdigest()
        if digest not in self.drawn:
            with Image.open(BytesIO(png)) as image:
                path = self.folder / f'{digest[:24]}.webp'
                image.convert('RGB').save(path, format='WEBP', quality=88, method=3)
                self.drawn[digest] = dict(image='images/' + path.name, width=image.width, height=image.height)
        return self.drawn[digest]


def _follow(command, action):
    """A branch can complete an operation. Returning to its parent always restores the actual earlier state."""
    if command.startswith('makina 共同经历 明细 '):
        return action == command.replace(' 明细 ', ' ')
    for start, choices in (
            ('makina 挑首歌', ('makina 自主练习', 'makina 适用目标', 'makina 加入清单 自主', 'makina 偏好')),
            ('makina 羁绊故事', ('makina 羁绊', 'makina 故事', 'makina 成长礼物')),
            ('makina 回忆相册', ('makina 个人回忆', 'makina 回忆', 'makina 月报', 'makina 季度', 'makina 周年', 'makina 回信')),
            ('makina 分享 ', ('makina 确认分享', 'makina 取消分享')),
            ('makina 收藏回忆 ', ('makina 取消收藏 ',)),
            ('makina 清空清单', ('makina 确认清空清单',)),
            ('makina 试穿 ', ('makina 商品 ', 'makina 收藏目标 ', 'makina 装备 ')),
            ('makina 商品 ', ('makina 兑换 ',)),
            ('makina 兑换 ', ('makina 装备 ',)),
            ('makina 装备 ', ('makina 卸下 ',)),
            ('makina 收藏目标 ', ('makina 取消收藏目标',)),
            (('makina 个人回忆', 'makina 成长对照', 'makina 季度', 'makina 周年'), ('makina 自主练习',)),
            ('makina 自主练习', ('makina 加入清单 自主 ',)),
            ('makina 回信', ('makina 加入清单 ', 'makina 分享 回信 ')),
    ):
        if command.startswith(start):
            return action.startswith(choices)
    return False


class Capture:
    def __init__(self, room, actor, pictures):
        self.room, self.actor, self.pictures = room, actor, pictures
        self.pages = {}

    async def visit(self, key, title, command, *, change='', parent='', following=None, pressed=''):
        reply = await self.room.say(pressed or command)
        channel = self.room.channel
        one = channel and channel.kind == 'onebot'
        if one:
            channel = None
        if channel and '进度待更新' in reply.text:
            # An explicit import/day change in a fixture requires the ordinary sync gate.
            update = dict(channel.buttons)['更新进度']
            await self.room.say(update)
            reply = await self.room.say(pressed or command)
        if channel:
            assert '没有执行' not in reply.text, (self.actor.slug, key, command, pressed, reply.text)
        check_visible(reply.text, reply.controls)
        assert_public('\n'.join((reply.text, reply.caption, *reply.notices)))
        if not reply.text or len(reply.controls) > 10:
            raise ValueError(f'{self.actor.slug}/{key} 收到空回复或过多按钮')
        private = ()
        if command.startswith(('makina 分享 ', 'makina 确认分享')):
            private = (self.actor.alias, '小夏')
            if any(name in reply.text for name in private):
                raise ValueError(f'{key} 分享文字带有玩家信息')
            if not reply.card:
                raise ValueError(f'{key} 缺少分享图 {reply.text}')
        page = dict(title=title, command=command, stamp=self.room.stamp, change=change, parent=parent,
                    text=reply.text, caption=reply.caption, buttons=[], external=[], totals=self.room.totals(),
                    **self.pictures(reply, f'{self.actor.slug}/{key} {command}', private))
        keyboard = build_keyboard(reply.controls, issued=reply.keyboard)
        buttons = [(b.render_data.label, b.action.data) for row in keyboard.content.rows for b in row.buttons] if keyboard else []
        links, manual = plan(reply.controls)
        if channel:
            assert buttons == channel.buttons, (self.actor.slug, key, command, buttons, channel.buttons)
            buttons = channel.buttons
            page['pressed'] = pressed or command
            page['quoted'] = bool(getattr(pressed, 'reference', None))
        else:
            assert list(links) == buttons and not reply.caption
        assert not re.search(r'~[a-f0-9]{16}|#[a-f0-9]{12}', (keyboard.model_dump_json() if keyboard else '') + reply.text)
        if one:
            assert not self.room.channel.buttons
            for _, text in manual:
                if text in EXTERNAL:
                    assert text in self.room.channel.body, (key, text, self.room.channel.body)
            page['onebot'] = self.room.channel.body
            assert_public(page['onebot'])
            buttons = []
        page['keyboard'] = buttons
        self.pages[key] = page
        next_command = None
        if following and not following.songs and following.day is None:
            next_command = following.resolve(reply)
        for n, (label, action) in enumerate(reply.controls, 1):
            if action in EXTERNAL:
                if channel:
                    assert action in dict((b, a) for a, b in buttons), (self.actor.slug, key, action, buttons)
                page['external'].append([label, action, EXTERNAL[action]])
                continue
            parsed = parse(action)
            if parsed is None or parsed.page_name == '用法':
                raise ValueError(f'{key} 未识别的按钮 {label!r} {action!r}')
            if parent and not _follow(command, action):
                continue
            path, shown, pressed_key = [], label, ''
            if channel:
                from experience_buttons import selected, navigate, route
                if (label, action) in manual:
                    shown, pressed_key = selected(buttons, label, action)
                else:
                    pressed_key = next((b for _, b in buttons if b == ('makina 主页' if action == 'makina' else action)), '')
                if not pressed_key:
                    path = route(action, buttons)
                    pressed_key = action
            if action == next_command:
                self.path = path
                self.pressed = pressed_key
                target = str(int(key) + 1)
            else:
                target = f'{key}-{n}'
                with self.room.branch():
                    if path:
                        channel.buttons = buttons
                        await navigate(self.room, path)
                        assert pressed_key in {t for _, t in channel.buttons}
                    await self.visit(target, label, action, parent=key, pressed=pressed_key)
            page['buttons'].append(dict(label=label, command=action, to=target,
                                        wire=pressed_key, via=path, shown=shown, manual=(label, action) in manual and not pressed_key))
        if not parent and len(page['buttons']) + len(page['external']) != len(reply.controls):
            raise ValueError(f'{key} 路线未记录所有按钮')
        # The new home opens the picker before the existing page. Replay both actual presses.
        if not parent and channel and command == 'makina' and next_command in (
                'makina 自主练习', 'makina 适用目标', 'makina 周年'):
            self.path = (['makina 挑首歌'] if next_command != 'makina 周年' else
                         ['makina 回忆相册'] if 'makina 回忆相册' in {cmd for _, cmd in buttons} else
                         ['makina 更多', 'makina 回忆相册'])
            self.pressed = next_command
            page['buttons'].append(dict(label=following.title, command=next_command, to=str(int(key) + 1),
                                        wire=next_command, via=self.path, shown=following.title, manual=False))
        return reply

    async def walk(self):
        reply = None
        for n, step in enumerate(self.actor.route, 1):
            command = step.resolve(reply)
            change = step.apply(self.room)
            following = self.actor.route[n] if n < len(self.actor.route) else None
            if getattr(self, 'path', None):
                from experience_buttons import navigate
                self.room.channel.buttons = self.pages[str(n - 1)]['keyboard']
                await navigate(self.room, self.path)
                assert self.pressed in {cmd for _, cmd in self.room.channel.buttons}
                self.path = []
            pressed, self.pressed = getattr(self, 'pressed', ''), ''
            if not pressed:
                pressed = await self.room.start_step(command)
            reply = await self.visit(str(n), step.title, command, change=change, following=following, pressed=pressed)
        result = dict(id=self.actor.slug, name=self.actor.name, note=self.actor.note, pages=self.pages,
                      steps=len(self.actor.route))
        validate(result)
        return result


def validate(scene, directory=None):
    pages = scene['pages']
    expected = {str(n + 1) for n in range(scene['steps'])}
    if set(k for k, page in pages.items() if not page['parent']) != expected:
        raise ValueError('路线页码缺失')
    for key, page in pages.items():
        if not re.fullmatch(r'[1-9][0-9]*(?:-[1-9][0-9]*)*', key) or not page['text'].strip():
            raise ValueError(f'{key} 页码异常或缺少文字')
        if directory and 'image' in page and not (directory / page['image']).is_file():
            raise ValueError(f'{key} 图片缺失')
        if page['parent'] and page['parent'] != key.rpartition('-')[0]:
            raise ValueError(f'{key} 分支缺少返回路线')
        for button in page['buttons']:
            target = button['to']
            child = pages.get(target)
            if not child or child['command'] != button['command'] or child['change']:
                raise ValueError(f'{key} 按钮没有对应回复 {button}')
            if child['parent']:
                if child['parent'] != key:
                    raise ValueError(f'{key} 按钮指向其他分支')
            elif '-' in key or int(target) != int(key) + 1:
                raise ValueError(f'{key} 按钮跳过了中间操作')
            expected.add(target)
    if set(pages) != expected:
        raise ValueError('存在无法打开的回复')


def _compact(scenes, directory):
    """All real turns, including text fallback, with only three representative native images in the repository."""
    for scene in scenes:
        pages = {}
        for key, reply in scene['pages'].items():
            page = dict(reply)
            keep = (scene is scenes[0] and key == '1' or scene['id'] == 'solo' and key == '2'
                    or scene['id'] == 'shop' and not reply['parent'] and reply['command'] == 'makina 装备 301')
            if keep and 'image' in page:
                data = (directory / page['image']).read_bytes()
                page['image'] = 'data:image/webp;base64,' + b64encode(data).decode('ascii')
            else:
                for field in ('image', 'width', 'height'):
                    page.pop(field, None)
            pages[key] = page
        yield dict(scene, pages=pages)


def _document(template, scenes):
    data = json.dumps(scenes, ensure_ascii=False, separators=(',', ':')).replace('<', r'\u003c')
    return template.replace('<!--REPLIES-->', data)


def export(scenes, directory):
    for scene in scenes:
        validate(scene, directory)
    if len({scene['id'] for scene in scenes}) != len(scenes):
        raise ValueError('重复的场景')
    files = Path(__file__).with_name('experience_r2c.html')
    template = files.read_text(encoding='utf-8')
    for ext in ('css', 'js'):
        template = template.replace(f'/*{ext}*/', files.with_suffix('.' + ext).read_text(encoding='utf-8'))
    index = directory / 'index.html'
    index.write_text(_document(template, scenes), encoding='utf-8')
    compact = template.replace('离线体验 · 合成账号', '轻量版 · 合成账号').replace('离线 · 不发消息', '轻量版 · 不发消息')
    (directory / 'r2-round3-review.html').write_text(
        _document(compact, list(_compact(scenes, directory))), encoding='utf-8')
    with (directory / 'screens.tsv').open('w', encoding='utf-8', newline='') as output:
        table = csv.writer(output, delimiter='\t')
        table.writerow(('图片', '场景', '原生指令', '标题', '类型', '页面', '宽度', '高度'))
        for scene in scenes:
            for key, page in scene['pages'].items():
                table.writerow((page.get('image', ''), scene['name'], page['command'], page['title'],
                                '分支' if page['parent'] else '路线', f"index.html#{scene['id']}/{key}",
                                page.get('width', ''), page.get('height', '')))
    return index
