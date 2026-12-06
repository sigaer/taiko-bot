"""QQ command grammar. All outgoing language belongs to presentation."""
from dataclasses import dataclass
import re

from .adaptive import CONFIG

ROUTE = re.compile(r'^/?(?:我的\s*(?:Makina|真希奈)|Makina|真希奈)(?:\s.*)?$', re.I)
PREFIX = re.compile(r'^/?(?:我的\s*)?(?:Makina|真希奈)', re.I)
PAGE_SIZE = 6


@dataclass(frozen=True)
class Command:
    page_name: str
    verb: str = 'view'
    number: int | None = None
    page: int = 1
    preference: str | None = None


def parse(text):
    text = text.strip()
    if not ROUTE.fullmatch(text):
        return None
    tail = PREFIX.sub('', text, count=1).strip()
    if tail in ('', '主页', '成长', '共同成长', '履历', '履历详情', '羁绊', '周计划', '帮助', '状态', '偏好', '方向', '强度'):
        return Command(tail or '主页')
    for label, verb, key in [('方向', 'focus', 'focus'), ('强度', 'intensity', 'intensities')]:
        head, _, choice = tail.partition(' ')
        if head == label and choice.strip() in CONFIG[key]:
            return Command(label, verb, preference=choice.strip())
    if tail == '卸下称号':
        return Command(tail, 'unequip')
    if tail in ('成就详情', '回忆详情', '准备卸下', '成就'):
        return Command(tail)
    match = re.fullmatch(r'(成就详情|回忆详情|试戴|商品|兑换|确认兑换|装备)\s+#?([1-9][0-9]{0,5})', tail)
    if match:
        verb = {'商品': 'quote', '兑换': 'purchase', '确认兑换': 'purchase', '装备': 'equip'}.get(match[1], 'view')
        return Command(match[1], verb, int(match[2]))
    match = re.fullmatch(r'同谱目标\s+#?([1-9][0-9]{0,15})(?:\s+([1-9][0-9]{0,5}))?', tail)
    if match:
        return Command('同谱目标', number=int(match[1]), page=int(match[2] or 1))
    if tail == '结算':
        return Command(tail, 'settle')
    match = re.fullmatch(r'(任务|委托|长期关注|本周练习记录|历史练习|奖励|历史|选择练习|成就|回忆|商店|背包|称号|履历成就)(?:\s+(?:第)?([1-9][0-9]{0,5})(?:页)?)?', tail)
    if match:
        return Command('成就主题' if match[1] == '成就' else match[1], page=int(match[2] or 1))
    match = re.fullmatch(r'(详情|接受|放弃|替换)\s+#?([1-9][0-9]{0,15})', tail)
    if match:
        return Command(match[1], {'详情': 'view', '接受': 'accept', '放弃': 'abandon', '替换': 'replace'}[match[1]], int(match[2]))
    return Command('用法')
