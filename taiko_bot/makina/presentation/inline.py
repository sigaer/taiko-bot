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
    import re
    lines = []
    for line in text.splitlines():
        if any(line == f'{label}「{cmd}」' for label, cmd in controls):
            continue
        line = re.sub(r'「makina 加入清单 (?:自主|目标|回忆) [0-9]+」', '', line)
        line = re.sub(r'「makina 回忆卡 [0-9]+」', '', line)
        if line.startswith(('「makina 移出清单 编号」', '「makina 清单上移 编号」')):
            continue
        line = line.replace('发送「makina 故事 编号」阅读', '点下方按钮阅读')
        line = line.replace('发「makina 清单」就能打开清单，其他入口也一样。', '从下方选择分类或打开常用页面。')
        line = line.replace('发「taikoupdate」', '点「更新成绩」').replace('发「更新hiroba」', '点「更新成绩」')
        line = line.replace('发「推荐歌曲 换一批」', '点「换一批」')
        if line.startswith('预览在当前聊天里可见。'):
            line = '预览在当前聊天里可见。10 分钟内可确认或取消，确认后只在这里分享。'
        line = re.sub('确认请发送「makina 兑换 [0-9]+」。', '请核对后再确认。', line)
        line = line.replace('发「makina 结算」', '点「查看练习进度」').replace('的指令，放进', '，放进')
        lines.append(line)
    return '\n'.join(lines)
