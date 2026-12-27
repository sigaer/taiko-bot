"""Compose a QQ keyboard from verified display choices and the channel's capabilities."""
from dataclasses import replace
import re

from . import checklist, editions, interaction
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
            return [(f'{label}编号 {n}', f'makina {action} {n}') for n in basis['rows'][int(top):]] + [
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


def _book(cmd, basis):
    if basis.get('quote'):
        return '笔兑换'
    if basis.get('preview'):
        return '次分享'
    page = cmd.page_name
    if page in ('清单', '清空清单'):
        return '清单'
    if page in ('月报', '回信'):
        return '信册'
    if page in ('个人回忆', '回忆卡', '收藏回忆', '取消收藏', '整理回忆'):
        return '回忆册'
    if page in ('称呼', '习惯提示', '方向', '强度', '偏好'):
        return '偏好'
    if page in ('主页', '结算') and any('加入清单' in t for t in basis.get('offered', ())):
        return '练习册'
    if page in ('季度', '周年', '取消分享', '主页'):
        return '纪念册'
    return '练习册' if page in ('结算', '适用目标', '自主练习', '任务', '委托', '历史练习') else '衣橱'


def _phrasing(label, text, basis):
    if text in ('取消兑换', '保留清单'):
        return label, text
    action = parse(text)
    if not action or not interaction.contextual(action) or action.button_ref or action.share_ref:
        raise UnsafeCopy('unrecognized page choice')
    if action.verb == 'r2.list_add':
        if action.number:
            if action.preference == '目标' and action.number in basis.get('listed', ()):
                label = label.replace('加入', '已在清单 · ')
                return label, '查看' + re.sub(r'[^第首0-9]', '', label)
            if basis.get('full'):
                return '清单已满 · 查看', '查看清单'
            return label, label.replace(' ', '')
        role = checklist.WORDS.get(action.preference)
        if role and role not in basis.get('ideas', {}):
            return '查' + action.preference + '候选', '查' + action.preference + '候选'
    if action.verb == 'r2.share':
        return label, '预览' + action.preference
    if action.verb == 'purchase':
        return label, '确认兑换'
    return label, text.removeprefix('makina ')


def _choices(cmd, reply, basis):
    # Retain only the parameters a contextual operation needs. No directory,
    # ordinary navigation, captions, names or media are stored in the receipt.
    rows = []
    for label, text in _unique(_links(cmd, reply, basis)):
        if text == '推荐歌曲 换一批':
            rows.append((label, text, '换一批'))
        elif text in interaction.EXTERNAL or ((a := parse(text)) and interaction.direct(a)):
            rows.append((label, text, ''))
        else:
            label, phrase = _phrasing(label, text, basis)
            if phrase == '查看清单':
                if not any(t == 'makina 清单' for _, t, _ in rows):
                    rows.append((label, 'makina 清单', ''))
            else:
                rows.append((label, text, phrase))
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
    if any(phrase for _, _, phrase in rows):
        number = editions.reserve(ledger, grant, basis)
        book = _book(cmd, dict(basis, offered=tuple(t for _, t, _ in rows)))
        heading = (f'第{number}{book}' if book in ('笔兑换', '次分享')
                   else f'{book}第{number}' + ('版' if book in ('清单', '偏好') else '页'))
    for label, text, phrase in rows:
        if phrase:
            if book in ('笔兑换', '次分享') and phrase in ('确认兑换', '取消兑换', '确认分享', '取消分享'):
                key = phrase[:2] + heading
            else:
                key = heading + ' ' + phrase
            if key in choices:
                raise UnsafeCopy('ambiguous page choice')
            choices[key] = '查看清单' if phrase.startswith(('查看第', '查看清单')) else text
            text = 'makina ' + key
        buttons.append((label, text))
    if choices:
        receipt = replace(receipt, edition=editions.record(basis, number, choices))
    if cmd.verb == 'discard':
        heading = '已取消兑换，星砂未扣除。' + heading
    return replace(prepared, reply=with_keyboard(reply, buttons, heading), receipt=receipt)


def with_keyboard(reply, buttons, heading=''):
    from .presentation.inline import clickable
    buttons = interaction.wire(tuple(_unique(buttons)))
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
            links.append(('返回原页', 'makina ' + cmd.selection))
        elif cmd.page_name != '主页':
            parts = [cmd.page_name] + ([cmd.preference] if cmd.preference else [])
            if cmd.page > 1 or cmd.number:
                parts.append(str(cmd.number or cmd.page))
            value = 'makina ' + ' '.join(parts)
            if (a := parse(value)) and interaction.direct(a):
                links.append(('返回原页', value))
    else:
        text = '按钮已失效，这次操作没有执行。请重新打开页面，核对当前内容。'
        links = [('下次清单', 'makina 清单'), ('回信', 'makina 回信'), ('商店', 'makina 商店'),
                 ('个人回忆', 'makina 个人回忆')]
    links.append(('返回原页', 'makina 主页') if isinstance(error, NeedsSync) and cmd.page_name == '主页' else HOME)
    return with_keyboard(RenderedReply(text, tuple(links)), links)
