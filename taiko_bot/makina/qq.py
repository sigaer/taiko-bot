"""QQ command grammar. All outgoing language belongs to presentation."""
from dataclasses import dataclass, replace
import re

from .adaptive import CONFIG
from .button_scope import split

ROUTE = re.compile(r'^/?(?:我的\s*(?:Makina|真希奈)|Makina|真希奈)(?:\s.*)?$', re.I)
PREFIX = re.compile(r'^/?(?:我的\s*)?(?:Makina|真希奈)', re.I)
PAGE_SIZE = 6
# Per-practice pages are gone. Buttons on older messages and typed habits open the list instead.
RETIRED = re.compile(r'(?:详情|接受|放弃|替换|同谱目标|选择练习|长期关注)(?:\s+\S+){0,2}')


@dataclass(frozen=True)
class Command:
    page_name: str
    verb: str = 'view'
    number: int | None = None
    page: int = 1
    preference: str | None = None
    # Filled by the dispatcher. Never accepted from the command string.
    conversation: str = ''
    attempt: str = ''
    # The preview button carries an opaque reference. Empty means typed,
    # None means no eligible preview existed at the first snapshot.
    share_ref: str | None = ''
    button_ref: str = ''
    browse: bool = False
    bot: str = ''
    edition: int | str = 0
    selection: str = ''
    back: str = ''
    public_preview: bool = False


def parse(text):
    plain, ref = split(text.strip())
    action = _parse(plain)
    return replace(action, button_ref=ref) if action and ref else action


def _parse(text):
    if not ROUTE.fullmatch(text):
        return None
    tail = PREFIX.sub('', text, count=1).strip()
    # A choice is meaningful only inside its delivered, numbered source.
    # Never fall through from a malformed selection to a typed operation.
    if match := re.fullmatch(r'(?:(?:确认|取消)第([1-9][0-9]{0,14})(?:笔兑换|次分享)|第([1-9][0-9]{0,14})笔兑换 收藏目标 [0-9]{1,6})|'
                             r'(?:练习册|回忆册|衣橱|偏好|清单|信册|纪念册)第([1-9][0-9]{0,14})[页版] [一-鿿0-9 ]{1,30}', tail):
        return Command('选取', 'select', edition=int(match[1] or match[2] or match[3]), selection=tail)
    if match := re.fullmatch(r'故事目录 第([1-9][0-9]{0,3})页', tail):
        return Command('故事', page=int(match[1]))
    if tail in ('清单置顶', '清单移出'):
        return Command('清单', preference=tail)
    if tail in ('', '主页', '成长', '共同成长', '履历', '履历详情', '羁绊', '周计划', '帮助', '用法', '状态', '偏好', '方向', '强度'):
        return Command(tail or '主页')
    for label, verb, key in [('方向', 'focus', 'focus'), ('强度', 'intensity', 'intensities')]:
        head, _, choice = tail.partition(' ')
        choice = {'适当': '均衡'}.get(choice.strip(), choice.strip()) if key == 'intensities' else choice.strip()
        if head == label and choice in CONFIG[key]:
            return Command(label, verb, preference=choice)
    if tail == '卸下称号':
        return Command(tail, 'unequip')
    if tail in ('成就详情', '回忆详情', '准备卸下', '成就'):
        return Command(tail)
    match = re.fullmatch(r'(成就详情|回忆详情|试戴|商品|兑换|确认兑换|装备)\s+#?([1-9][0-9]{0,5})', tail)
    if match:
        verb = {'商品': 'quote', '兑换': 'purchase', '确认兑换': 'purchase', '装备': 'equip'}.get(match[1], 'view')
        return Command(match[1], verb, int(match[2]))
    if tail == '更新并结算':
        return Command(tail, 'sync_settle')
    if tail == '结算':
        return Command(tail, 'settle')
    chat = re.fullmatch(r'聊聊(?:\s+(热身|休息|回忆))?', tail)
    if chat:
        return Command('聊聊', preference=chat[1])
    detail = re.fullmatch(r'共同经历\s+明细(?:\s+(?:第)?([1-9][0-9]{0,5})(?:页)?)?', tail)
    if detail:
        return Command('共同经历', page=int(detail[1] or 1), preference='明细')
    from . import features
    command = features.parse(tail)
    if command:
        return command
    match = re.fullmatch(r'(适用目标|共同经历|任务|委托|本周练习记录|历史练习|奖励|历史|成就|回忆|商店|背包|称号|履历成就)(?:\s+(?:第)?([1-9][0-9]{0,5})(?:页)?)?', tail)
    if match:
        return Command('成就主题' if match[1] == '成就' else match[1], page=int(match[2] or 1))
    if RETIRED.fullmatch(tail):
        return Command('任务')
    # Both paths give public help without a grant. Keep a malformed
    # command distinguishable from an intentional request for usage.
    return Command('用法', 'unknown')
