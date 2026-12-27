"""One set of notices and hand-entered commands for the card and its text fallback."""
from dataclasses import replace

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
    for line in instructions(reply.controls):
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
    return height
