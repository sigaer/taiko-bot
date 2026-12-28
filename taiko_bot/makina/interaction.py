"""Separate portable controls from choices requiring a signed delivery and an exact QQ reference."""
from .presentation.safety import UnsafeCopy, check_visible, safe_name
from .qq import parse

EXTERNAL = frozenset(('推荐歌曲', '推荐歌曲 换一批', 'taikoupdate', '更新hiroba'))
# Page numbers and category filters select a window of the *current* account.
# A theme number denotes its published season. Item and memory numbers stay private.
PAGES = frozenset((
    '主页', '帮助', '更多', '羁绊', '回信', '月报', '清单', '清空清单', '自主练习', '适用目标',
    '共同经历', '聊聊', '偏好', '方向', '强度', '成长', '共同成长', '成长礼物', '周计划', '状态',
    '任务', '委托', '历史练习', '本周练习记录', '奖励', '历史', '个人回忆', '回忆', '履历',
    '履历详情', '履历成就', '成就', '成就主题', '故事', '称呼', '成长对照', '季度', '周年',
    '习惯提示', '衣橱', '装扮商店', '商店', '主题', '档案商店', '背包', '称号', '收藏目标', '准备卸下',
))
CATALOG = frozenset(('主题',))


def navigation(action):
    if action.button_ref or action.share_ref:
        return False
    if action.verb == 'r2.review':
        return action.page_name in ('回信', '月报') and action.number is None
    return action.verb == 'view' and (action.page_name in CATALOG or
                                     action.number is None and action.page_name in PAGES)


def plan(controls):
    """Split logical choices into buttons and explicit instructions, never unbind a tag."""
    links, manual = {}, []
    check_visible('', controls)
    for label, text in controls:
        if not label or safe_name(label) != label or not text or safe_name(text) != text:
            raise UnsafeCopy('invalid keyboard text')
        if text in EXTERNAL:
            manual.append((label, text))
            continue
        action = parse(text)
        if (not action or action.page_name == '用法' or action.button_ref or action.share_ref
                or any(c in text for c in '@<>[]~')
                or action.verb == 'r2.nickname' and action.preference != '默认'):
            raise UnsafeCopy('invalid keyboard command')
        if navigation(action) or action.verb == 'sync_settle':
            # Bare makina remains the explicit start/sync command.
            links.setdefault('makina 主页' if action.page_name == '主页' else text, label)
        else:
            manual.append((label, text))
    if controls and not links:
        links['makina 更多'] = '更多'
    return tuple((label, text) for text, label in links.items()), tuple(manual)


def portable(text):
    if text in EXTERNAL:
        return text != '推荐歌曲 换一批'
    action = parse(text)
    return bool(action and not action.button_ref and not action.share_ref and
                (direct(action) or (action.number is None and action.verb in (
                    'focus', 'intensity', 'r2.habits', 'r2.nickname', 'r2.tidy', 'r2.list_keep'))))


def instructions(controls, shown=''):
    """Positions like 第 1 首 are not necessarily the ids accepted by the command."""
    return tuple(f'{label}「{text}」' for label, text in plan(controls)[1] if portable(text) and f'「{text}」' not in shown)


def contextual(action):
    if action.verb == 'r2.nickname':
        return action.preference == '默认'
    if action.verb == 'view':
        return action.page_name in ('回忆卡', '季度', '回忆详情', '试穿', '成就详情', '试戴')
    return action.verb in ('focus', 'intensity', 'quote', 'purchase', 'equip', 'unequip', 'r2.takeoff',
                           'r2.list_clear', 'r2.list_keep', 'r2.list_remove', 'r2.list_top', 'r2.list_add',
                           'r2.review', 'r2.share', 'r2.confirm', 'r2.cancel', 'r2.habits', 'r2.favorite',
                           'r2.unfavorite', 'r2.tidy', 'r2.goal', 'r2.goal_clear')


def direct(action):
    # No implicit settlement on ordinary navigation. 结算 explicitly asks for it.
    return (navigation(action) or action.public_preview or action.verb in ('settle', 'sync_settle') or
            action.verb == 'view' and action.page_name == '故事')


def wire(controls):
    """Final allowlist, shared by text fallback and QQ markdown. Never accept a legacy tag here."""
    check_visible('', controls)
    for label, text in controls:
        if not label or safe_name(label) != label or not text or safe_name(text) != text:
            raise UnsafeCopy('invalid action')
        if text in EXTERNAL and text != '推荐歌曲 换一批':
            continue
        from .card_choices import requires_reply
        if requires_reply(text):
            continue
        action = parse(text)
        if (not action or action.button_ref or action.share_ref or any(c in text for c in '@<>[]~#')
                or not direct(action)):
            raise UnsafeCopy('unbound action')
    return controls
