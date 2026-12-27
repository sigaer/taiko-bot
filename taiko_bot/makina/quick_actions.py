"""Compose a QQ keyboard from verified display choices and the channel's capabilities."""
from dataclasses import replace
import re
from unicodedata import normalize

from . import card_choices, editions, interaction
from .presentation.safety import UnsafeCopy, check_visible
from .qq import parse

HOME = ('返回主页', 'makina 主页')
MORE = ('更多', 'makina 更多')
MENUS = {
    '练习菜单': ('自主练习', '清单', '适用目标', '任务', '历史练习', '偏好', '结算', '奖励'),
    '成长菜单': ('成长', '成长礼物', '周计划', '共同经历', '成长对照', '履历', '成就', '历史'),
    '收藏菜单': ('商店', '衣橱', '主题', '档案商店', '收藏目标', '称号', '背包', '回忆'),
    '往来菜单': ('回信', '月报', '季度', '周年', '故事', '称呼', '习惯提示', '聊聊', '羁绊'),
}
RECOMMEND = (('查看推荐', '推荐歌曲'), ('换一批', '推荐歌曲 换一批'))
LIMIT = 10


def _unique(rows):
    seen = set()
    for label, text in rows:
        text = 'makina 主页' if text == 'makina' else text
        if text not in seen:
            yield label, text
            seen.add(text)


def _links(cmd, reply, basis):
    page = cmd.page_name
    links = list(reply.controls)
    if page == '故事' and cmd.number is None:
        stories = [r for r in reply.screen.feature.rows if r.open]
        stories.sort(key=lambda r: r.read)
        start = min(cmd.page - 1, max(0, (len(stories) - 1) // 6)) * 6
        step = start // 6 + 1
        links = [(f'{r.number} · {r.title}', f'makina 故事 {r.number}') for r in stories[start:start + 6]]
        if start:
            links.append(('上一页', f'makina 故事目录 第{step - 1}页'))
        if start + 6 < len(stories):
            links.append(('下一页', f'makina 故事目录 第{step + 1}页'))
        return links + [('成长礼物', 'makina 成长礼物'), HOME]
    if page in ('衣橱', '卸下') and not cmd.preference and len(links) < LIMIT:
        links.insert(0, ('称号', 'makina 称号'))
    if page == '更多':
        if cmd.preference in MENUS:
            return [(name, 'makina ' + name) for name in MENUS[cmd.preference]] + ([MORE] if cmd.preference == '往来菜单' else [MORE, HOME])
        return links[:5] + [(name, 'makina ' + name) for name in MENUS] + [HOME]
    if page == '主页':
        first = [row for row in links if row[1] in interaction.EXTERNAL or
                 row[1].startswith(('makina 故事', 'makina 回忆卡', 'makina 回忆详情'))]
        if basis['update']:
            first.append(('更新成绩', basis['update']))
        first += [('查看练习进度', 'makina 结算'), ('自主练习', 'makina 自主练习'),
                  ('下次清单', 'makina 清单'), ('回信', 'makina 回信'), MORE]
        links = first + links
    if page in ('任务', '委托', '历史练习', '偏好', '方向', '强度', '适用目标'):
        recommend = RECOMMEND if basis.get('sheet') else RECOMMEND[:1]
        if page == '适用目标':
            if len(links) < LIMIT and basis.get('sheet'):
                links.append(RECOMMEND[1])
        elif page in ('方向', '强度'):
            if len(links) < LIMIT and basis.get('sheet'):
                links.insert(0, RECOMMEND[1])
        else:
            links = [*recommend, ('原目标', 'makina 适用目标'), *links]
        if page == '偏好':
            links += [('习惯提示', 'makina 习惯提示')]
    if page == '清单' and basis['rows']:
        if cmd.preference in ('清单置顶', '清单移出'):
            top = cmd.preference == '清单置顶'
            label, action = ('先练', '清单上移') if top else ('移出', '移出清单')
            return [(f'{label}第{i}首', f'makina {action} {n}')
                    for i, n in enumerate(basis['rows'], 1) if not top or i > 1] + [
                ('回到清单', 'makina 清单'), HOME]
        edit = [('选择移出', 'makina 清单移出')]
        if len(basis['rows']) > 1:
            edit.append(('选择置顶', 'makina 清单置顶'))
        links = edit + links
    if page == '清空清单':
        if not basis['rows']:
            return [('回到清单', 'makina 清单'), HOME]
        links = [('取消清空', '保留清单') if text == 'makina 清单' else (label, text) for label, text in links]
    if cmd.back and cmd.verb == 'r2.list_add':
        links.insert(0, ('返回原信', cmd.back))
    if cmd.verb == 'r2.cancel' and basis.get('again'):
        links.insert(0, ('重新预览', basis['again']))
    if basis.get('quote') and any(t.startswith('makina 兑换 ') for _, t in links):
        links.insert(1, ('取消兑换', '取消兑换'))
    if page == '结算':
        links.append(('下次清单', 'makina 清单'))
    return links


def _choices(cmd, reply, basis):
    # Retain only the parameters a contextual operation needs. No directory,
    # ordinary navigation, captions, names or media are stored in the receipt.
    rows = []
    for label, text in _unique(_links(cmd, reply, basis)):
        special = text in ('推荐歌曲 换一批', '保留清单', '取消兑换')
        action = parse(text)
        if special or (action and interaction.contextual(action) and not interaction.direct(action) and not action.button_ref and not action.share_ref):
            if action and action.verb == 'r2.list_add' and action.number and basis.get('full'):
                if not any(t == 'makina 清单' for _, t, _ in rows):
                    rows.append(('清单已满 · 查看', 'makina 清单', False))
            else:
                rows.append((label, text, True))
        elif text in interaction.EXTERNAL or (action and interaction.direct(action)):
            rows.append((label, text, False))
        else:
            raise UnsafeCopy('unknown card action')
    while len(rows) > LIMIT:
        # These are also in the directory or on the main page.
        removable = next((i for i in reversed(range(len(rows))) if rows[i][1] in
                          ('makina 主页', 'makina 周计划', 'makina 聊聊', 'makina 商店', 'makina 羁绊',
                           'makina 偏好', 'makina 个人回忆', 'makina 自主练习', '推荐歌曲')), None)
        if removable is None:
            raise UnsafeCopy('too many choices')
        rows.pop(removable)
    return rows


def bind(ledger, grant, cmd, prepared):
    basis = dict(prepared.basis)
    reply, receipt = prepared.reply, prepared.receipt
    rows = _choices(cmd, reply, basis)
    heading, buttons, choices = '', [], {}
    counts, order = card_choices.positions(rows)
    for label, text, bound in rows:
        if bound:
            key = card_choices.phrase(label, text, basis, counts, order)
            if not card_choices.natural(key) or key in choices:
                raise UnsafeCopy('ambiguous or unknown card choice')
            choices[key] = '查看清单' if key.startswith('查看已加入') else text
            if key.startswith('查看已加入'):
                label = label.replace('加入', '已在清单 · ')
            elif key.startswith(('查热身', '查延续', '查挑战', '移出第', '置顶第')) or re.fullmatch(r'回忆卡? [0-9]+', label):
                label = key
            text = 'makina ' + key
        buttons.append((label, text))
    if choices:
        receipt = replace(receipt, edition=editions.record(basis, choices))
    if cmd.verb == 'discard':
        heading = '已取消兑换，星砂未扣除。' + heading
    return replace(prepared, reply=with_keyboard(reply, buttons, heading), receipt=receipt)


def with_keyboard(reply, buttons, heading=''):
    from .presentation.inline import clickable
    buttons = interaction.wire(tuple((label, 'makina 主页' if cmd == 'makina' else cmd) for label, cmd in buttons))
    for col in (0, 1):
        if len({''.join(normalize('NFKC', row[col]).split()).casefold() for row in buttons}) != len(buttons):
            raise UnsafeCopy('duplicate keyboard action')
    text = clickable(reply.text, reply.controls)
    notes = tuple(filter(None, (clickable(n, reply.controls) for n in reply.notices)))
    text = '\n'.join(filter(None, (text, heading)))
    check_visible(text, buttons)
    return replace(reply, keyboard=buttons, heading=heading, text=text, notices=notes)


def recovery(cmd, error):
    from .button_scope import NeedsSync
    from .presentation.models import RenderedReply
    if isinstance(error, NeedsSync):
        text = '当前账号的练习进度待更新。点「更新进度」结算已有成绩，再点下方入口返回。'
        links = [('更新进度', 'makina 结算')]
        if cmd.selection:
            links.append(('重新选择', 'makina 更多'))
        elif cmd.page_name != '主页':
            parts = [cmd.page_name] + ([cmd.preference] if cmd.preference else [])
            if cmd.page > 1 or cmd.number:
                parts.append(str(cmd.number or cmd.page))
            value = 'makina ' + ' '.join(parts)
            if (a := parse(value)) and interaction.direct(a):
                links.append(('返回原页', value))
    else:
        text = ('未能核对原卡，这次操作没有执行。请从下方重新选择。若仍无法关联原卡，请更新 QQ 后再试。'
                if cmd.verb == 'select' and not cmd.edition else '按钮已失效，这次操作没有执行。请从下方重新选择。')
        links = [('下次清单', 'makina 清单'), ('回信', 'makina 回信'), ('重新选商品', 'makina 商店'),
                 ('个人回忆', 'makina 个人回忆')]
    links.append(('返回原页', 'makina 主页') if isinstance(error, NeedsSync) and cmd.page_name == '主页' else HOME)
    return with_keyboard(RenderedReply(text, tuple(links)), links)
