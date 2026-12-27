"""QQ text buttons have no trusted return channel. Only offer current-account navigation."""
from .presentation.safety import UnsafeCopy, check_visible, safe_name
from .qq import parse

EXTERNAL = frozenset(('推荐歌曲', '推荐歌曲 换一批', 'taikoupdate', '更新hiroba'))
# Page numbers and category filters select a window of the *current* account.
# Stable public catalog numbers can preview an outfit without creating a quote.
PAGES = frozenset((
    '主页', '帮助', '更多', '羁绊', '回信', '月报', '清单', '清空清单', '自主练习', '适用目标',
    '共同经历', '聊聊', '偏好', '方向', '强度', '成长', '共同成长', '成长礼物', '周计划', '状态',
    '任务', '委托', '历史练习', '本周练习记录', '奖励', '历史', '个人回忆', '回忆', '履历',
    '履历详情', '履历成就', '成就', '成就主题', '故事', '称呼', '成长对照', '季度', '周年',
    '习惯提示', '衣橱', '装扮商店', '商店', '主题', '档案商店', '背包', '称号', '收藏目标', '准备卸下',
))
CATALOG = frozenset(('试穿', '主题', '成就详情'))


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
        if navigation(action):
            # Bare makina remains the explicit start/sync command.
            links.setdefault('makina 主页' if action.page_name == '主页' else text, label)
        else:
            manual.append((label, text))
    if controls and not links:
        links['makina 更多'] = '更多'
    return tuple((label, text) for text, label in links.items()), tuple(manual)


def instructions(controls, shown=''):
    """Positions like 第 1 首 are not necessarily the ids accepted by the command."""
    return tuple(f'{label}「{text}」' for label, text in plan(controls)[1] if f'「{text}」' not in shown)
