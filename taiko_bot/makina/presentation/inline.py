"""One set of notices and hand-entered commands for the card and its text fallback."""
from dataclasses import replace
import re

from ..interaction import instructions
from . import copy, parts
from .canvas import BODY, INNER, MARGIN, TEAL
from .models import AnonymousPage
from .safety import check_visible


def _lines(*blocks):
    return tuple(dict.fromkeys(line for block in blocks for line in block.splitlines() if line))


def gains(screen):
    return _lines(screen.collection.announcement, screen.legacy.announcement)


def complete(reply, screen=None):
    # Feature pages (including anonymous preview failures) can have no scene.
    # Never attach private settlement facts to any part of a sharing flow.
    notes = _lines(reply.caption)
    if screen and screen.page not in ('share_preview', 'share_card', 'share_cancel') and not isinstance(
            reply.screen, AnonymousPage):
        notice = copy.notice_text(screen.notice) if screen.notice.completed and not screen.companion else ''
        notes = _lines(*notes, notice, *gains(screen))
    actions = instructions(reply.controls, reply.text)
    extra = tuple(n for n in notes if n not in reply.text)
    heading = ('本次收获',) if extra and '本次收获' not in reply.text else ()
    text = '\n'.join((reply.text, *actions, *heading, *extra)).strip()
    check_visible(text, reply.controls)
    return replace(reply, text=text, caption='', notices=notes)


def _compact(value):
    return ''.join(value.split())


def finish_picture(c, height, reply):
    # Some layouts already draw the receipt or prompt, sometimes across lines.
    # Compare with the actual ink, not the fallback transcript.
    shown = _compact(''.join(c.strings))
    notes = [line for line in reply.notices if _compact(line) not in shown]
    shown += _compact(''.join(notes))
    actions = []
    for line in (() if reply.keyboard is not None else instructions(reply.controls)):
        command = line[line.rindex('「'):]
        if _compact(command) not in shown:
            actions.append(line if line in reply.text else command)
    for title, lines in (('本次收获', notes), ('发送指令', actions)):
        if not lines:
            continue
        top, mark = height - MARGIN + 20, len(c.ops)
        x, width = MARGIN + 32, INNER - 64
        y = top + 20
        if actions is lines or any(line.startswith(('新成就', '回忆解锁', '太鼓履历', '本次入账', '获得称号',
                                                    '成长等级', '羁绊等级', '成长礼物', '个人回忆')) for line in lines):
            y += c.text(x, y, title, 30, TEAL, 'bold', line=46)
        for line in lines:
            y += c.paragraph(x, y, line, 29, BODY, width=width, line=43)
        parts.card(c, mark, top, y + 22)
        height = y + 22 + MARGIN
    if reply.heading:
        height += c.text(MARGIN, height - MARGIN + 10, reply.heading, 27, TEAL, 'bold', line=42) + 10
    return height


def clickable(text, controls):
    """Keep receipts and fallback facts, remove only redundant instructions."""
    lines = []
    for line in text.splitlines():
        if any(line == f'{label}「{cmd}」' for label, cmd in controls):
            continue
        if line.startswith('下一步 · ') and '「' in line:
            line = line.partition('「')[0]
        line = line.replace('发「makina」', '点「返回主页」')
        line = line.replace('发「推荐歌曲」', '到「挑首歌」里选「推荐歌曲」')
        line = line.replace('发「推荐歌曲 换一批」', '到「练习偏好」里选「换一批」')
        line = re.sub(r'(?:先)?发「(?:taikoupdate|更新hiroba)」(?:更新成绩)?(?:，?再发「makina 结算」)?',
                      '回主页点「更新并结算」', line)
        line = line.replace('打完更新成绩，再发「makina 结算」', '打完回主页点「更新并结算」')
        if line.startswith('预览在当前聊天里可见。'):
            line = '预览在当前聊天里可见。10 分钟内可确认或取消，确认后只在这里分享。'
        line = line.replace('发「makina 结算」', '到「更多玩法」里点「只结算已有成绩」').replace('的指令，放进', '，放进')
        lines.append(line)
    return '\n'.join(lines)
