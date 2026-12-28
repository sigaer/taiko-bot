"""Natural card verbs. Only a delivered, scoped card can supply their arguments."""
from collections import Counter
import re

from . import checklist
from .presentation.safety import UnsafeCopy
from .qq import Command, PREFIX, parse

_FIXED = {
    'purchase': '确认兑换', 'r2.confirm': '确认分享', 'r2.cancel': '取消分享',
    'r2.goal': '设为收藏目标', 'r2.goal_clear': '取消目标', 'r2.nickname': '恢复默认称呼',
    'r2.favorite': '收藏回忆', 'r2.unfavorite': '取消收藏回忆', 'r2.tidy': '继续整理回忆',
    'r2.list_clear': '确认清空', 'r2.list_keep': '延续未完成的歌', 'unequip': '摘下称号',
}
_SIMPLE = {
    '取消兑换', '取消清空', '换一批', '确认换批', '查看已加入的歌', '加入清单', '按推荐排好',
    '核对价格', '试穿', '试戴', '换上', '查看成就', '翻开回忆', '查看回忆',
    '更近的一张', '更早的一张', '返回原信', '上一封', '下一封', '上一份', '下一份',
    '上一章', '下一章', '本章随笔', '返回本章', '查看本章', '查看随笔',
    '上一期', '下一期', '打开习惯提示', '关闭习惯提示', '重新预览',
    *_FIXED.values(),
}
_NATURAL = re.compile(
    r'换上「[^「」<>~#@]{1,35}」|(?:加入|移出|置顶|查看已加入的)第[1-9][0-9]?首|(?:查看|翻开)第[1-9][0-9]?张回忆|'
    r'(?:试穿|试戴|换上|核价|查看)第[1-9][0-9]?(?:件|个称号|项成就|段回忆)|'
    r'(?:加(?:热身|延续|挑战)|查(?:热身|延续|挑战)候选)|'
    r'预览(?:回信|回忆|季度|周年)分享|(?:选择方向|选择强度|卸下当前)[一-鿿]{1,10}|'
    r'(?:翻到|打开)第[0-9]{1,6}章(?:随笔)?|翻开序章')
_EXPLICIT = frozenset(('确认清空清单', '取消清空清单'))


def natural(phrase):
    return phrase in _SIMPLE or bool(_NATURAL.fullmatch(phrase))


def requires_reply(text):
    return text.startswith('makina ') and natural(text[7:])


def incoming(text, command, reference):
    # Even a malformed quoted command must not fall through to a typed write.
    phrase = PREFIX.sub('', text.strip(), count=1).strip()
    if (reference is not None or natural(phrase) or phrase in _EXPLICIT
            or command.verb == 'unknown' and phrase.startswith(('试穿', '试戴'))):
        return Command('选取', 'select', selection=phrase, edition='q' + reference if reference else '')
    # Legacy QQ shortcuts can open a fresh confirmation, but cannot take a
    # mutable quote, row or outfit as authorization. Never strip an old tag.
    if command.button_ref:
        return command
    if command.verb in ('purchase', 'equip', 'r2.goal'):
        from . import public_preview
        if command.number in public_preview.BY_NUMBER:
            return parse(public_preview.command(command.number))
        return Command('试戴', number=command.number) if command.verb == 'equip' else Command('商店')
    if command.verb == 'r2.list_add':
        if command.preference == '回忆':
            return Command('回忆卡', number=command.number)
        if command.preference in ('自主', '目标'):
            return Command('自主练习' if command.preference == '自主' else '适用目标')
        return Command('清单')
    if command.verb in ('r2.list_top', 'r2.list_remove', 'r2.list_keep'):
        return Command('清单', preference={'r2.list_top': '清单置顶', 'r2.list_remove': '清单移出'}.get(command.verb))
    if command.verb in ('r2.favorite', 'r2.unfavorite'):
        return Command('回忆卡', number=command.number)
    if command.verb == 'r2.takeoff':
        return Command('衣橱', preference=None if command.preference == '全部' else command.preference)
    if command.verb == 'unequip':
        return Command('准备卸下')
    if command.verb == 'r2.goal_clear':
        return Command('收藏目标')
    return command


def category(action):
    if action.verb == 'view':
        return action.page_name
    return action.verb


def positions(rows):
    counts = Counter()
    result = {}
    for _, text, bound in rows:
        if bound and (action := parse(text)):
            group = category(action)
            counts[group] += 1
            result[text] = counts[group]
    return counts, result


def phrase(label, text, basis, counts, order):
    if text in ('取消兑换', '保留清单', '推荐歌曲 换一批', '查看清单'):
        return {'取消兑换': '取消兑换', '保留清单': '取消清空', '推荐歌曲 换一批': '换一批',
                '查看清单': '查看已加入的歌'}[text]
    a = parse(text)
    verb, page = a.verb, a.page_name
    pos = order[text]
    many = counts[category(a)] > 1
    if verb in _FIXED:
        return _FIXED[verb]
    if verb == 'r2.list_add':
        if a.number:
            match = re.search(r'第\s*([0-9]+)\s*首', label)
            if a.preference == '目标' and a.number in basis.get('listed', ()):
                return f'查看已加入的第{match[1]}首' if match else '查看已加入的歌'
            return f'加入第{match[1]}首' if match else '加入清单'
        if a.preference == '推荐':
            return '按推荐排好'
        role = checklist.WORDS.get(a.preference)
        return '查' + a.preference + '候选' if role not in basis.get('ideas', {}) else '加' + a.preference
    if verb in ('r2.list_top', 'r2.list_remove'):
        n = basis['rows'].index(a.number) + 1
        return ('置顶' if verb == 'r2.list_top' else '移出') + f'第{n}首'
    if verb in ('focus', 'intensity'):
        return ('选择方向' if verb == 'focus' else '选择强度') + text.split()[-1]
    if verb == 'r2.takeoff':
        return '卸下当前' + a.preference
    if verb == 'r2.habits':
        return ('打开' if text.endswith('开') else '关闭') + '习惯提示'
    if verb == 'r2.share':
        return '重新预览' if label == '重新预览' else '预览' + a.preference + '分享'
    if verb == 'r2.review':
        return '返回原信' if label == '返回' else label
    if page == '季度':
        if label in ('上一章', '下一章'):
            return label
        return ('打开第' + str(a.number) + '章' + ('随笔' if text.endswith('随笔') else '')) if a.number else '翻开序章'
    if page == '回忆卡':
        if label in ('更近的一张', '更早的一张'):
            return label
        return f'翻开第{pos}张回忆' if many else '翻开回忆'
    if verb == 'quote':
        return f'核价第{pos}件' if many else '核对价格'
    if verb == 'equip':
        if label.startswith(('装备', '换上')) and len(label) > 2 and label != '装备称号':
            return f'换上「{label[2:]}」'
        return '换上'
    if page in ('试穿', '试戴'):
        return f'{page}第{pos}件' if many else page
    if page == '成就详情':
        return f'查看第{pos}项成就' if many else '查看成就'
    if page == '回忆详情':
        return f'查看第{pos}段回忆' if many else '查看回忆'
    raise UnsafeCopy('unmapped card action')
