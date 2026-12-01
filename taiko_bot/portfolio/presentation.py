"""Public, paginated recommendation text. A page is also the unit of delivery accounting."""
from collections import Counter
import re

from taiko_application.query.constant import PaginationContext, paginate_rows
from taiko_bot.recommendation_pilot.bot import _safe_title
from .bot import COURSES, LABELS
from .contracts import QUOTAS

PAGE_SIZE = 5


def parse_request(text, aliases):
    """Match the unified controls; single-dimension and target requests pass to V1."""
    match = re.fullmatch(rf'(?:{aliases})\s*(?:(换一批|刷新)|第\s*([1-9][0-9]?)\s*页)?',
                         text.strip(), re.IGNORECASE)
    if not match:
        return None
    return {'换一批': 'rotate', '刷新': 'refresh', None: 'query'}[match[1]], int(match[2] or 1)


def _page(batch, page):
    # Interleave the four module rankings, putting all goals on the first card
    # for their chart even when those goals have different ranks.
    ranks = Counter()
    cards, order = {}, {}
    for action in batch['activeActions']:
        module, chart = action['module'], action['chart_id']
        position = ranks[module], tuple(QUOTAS).index(module)
        ranks[module] += 1
        cards.setdefault(chart, []).append(action)
        order[chart] = min(order.get(chart, position), position)
    arranged = [cards[cid] for cid in sorted(cards, key=order.get)]
    visible, current, total = paginate_rows(PaginationContext(arranged, page, PAGE_SIZE))
    return visible, current, total, len(cards), ranks


def visible_actions(batch, page):
    cards, *_ = _page(batch, page)
    return [action['actionId'] for card in cards for action in card]


def _goal(action):
    module = action['module']
    status, goal = _safe_title(action['status']), _safe_title(action['goal'])
    details = []
    target = action.get('target')
    if module == 'flag' and type(target) is int:
        details.append(f'分数线 {target:,} 分')
    current = action.get('currentScore')
    if module in ('pb', 'flag') and type(target) is int and type(current) is int and current < target:
        details.append(f'还差 {target-current:,} 分')
    challenge = action.get('challenge')
    if type(challenge) is int:
        details.append(f'可选挑战 {challenge:,} 分')
    suffix = '（' + '，'.join(details) + '）' if details else ''
    return f'  {LABELS[module]} · {status} → {goal}{suffix}'


def render(batch, page):
    cards, current, pages, total, ranks = _page(batch, page)
    lines = [f'推荐歌曲 · {total} 张谱面 · 第{current}/{pages}页',
             ' · '.join(f'{LABELS[k]} {ranks[k]}' for k in QUOTAS)]
    missing = [f'{LABELS[k]} 缺 {n} 项' for k, n in batch['shortfalls'].items() if n > 0]
    if missing:
        lines.append('本批候选不足，' + '、'.join(missing) + '。')
    for card in cards:
        chart = card[0]
        lines.append(f"{_safe_title(chart['title'])} · {COURSES[chart['course']]} ★{chart['stars']}")
        lines.extend(_goal(action) for action in card)
    if current < pages:
        lines.append(f'下一页「推荐歌曲 第{current+1}页」')
    lines.append('换一批「推荐歌曲 换一批」 · 刷新「推荐歌曲 刷新」')
    return '\n'.join(lines)
