"""Public fields for one complete recommendation image and its delivery receipt."""
from collections import Counter
from dataclasses import dataclass
import re

from .bot import COURSES
from .contracts import QUOTAS
from .sheet_image import render_image

__all__ = ['parse_request', 'project', 'render_image']


@dataclass(frozen=True)
class Goal:
    action_id: str
    module: str
    status: str
    goal: str
    progress: str


@dataclass(frozen=True)
class ChartCard:
    title: str
    difficulty: str
    stars: int
    goals: tuple[Goal, ...]


@dataclass(frozen=True)
class Sheet:
    cards: tuple[ChartCard, ...]
    counts: dict[str, int]
    shortfalls: dict[str, int]

    @property
    def action_ids(self):
        return tuple(goal.action_id for card in self.cards for goal in card.goals)


def parse_request(text, aliases):
    """Match unified controls; single-dimension and target requests pass to V1."""
    match = re.fullmatch(rf'(?:{aliases})\s*(换一批|刷新)?', text.strip(), re.IGNORECASE)
    return {None: 'query', '换一批': 'rotate', '刷新': 'refresh'}[match[1]] if match else None


def _text(value):
    return re.sub(r'[\x00-\x1f\x7f]', ' ', str(value)).strip()


def _goal(action):
    module = action['module']
    target, current = action.get('target'), action.get('currentScore')
    details = []
    if module == 'flag' and type(target) is int:
        details.append(f'分数线 {target:,} 分')
    if module in ('pb', 'flag') and type(target) is int and type(current) is int and current < target:
        details.append(f'还差 {target-current:,} 分')
    challenge = action.get('challenge')
    if type(challenge) is int:
        details.append(f'可选挑战 {challenge:,} 分')
    return Goal(action['actionId'], module, _text(action['status']), _text(action['goal']), ' · '.join(details))


def project(batch):
    """Interleave module ranks and draw each distinct chart with all of its goals."""
    ranks = Counter()
    groups, order = {}, {}
    for action in batch['activeActions']:
        module, chart = action['module'], action['chart_id']
        position = ranks[module], tuple(QUOTAS).index(module)
        ranks[module] += 1
        groups.setdefault(chart, []).append(action)
        order[chart] = min(order.get(chart, position), position)

    cards = []
    for chart in sorted(groups, key=order.get):
        actions = groups[chart]
        first = actions[0]
        cards.append(ChartCard(_text(first['title']), COURSES[first['course']], first['stars'],
                               tuple(_goal(action) for action in actions)))
    return Sheet(tuple(cards), {m: ranks[m] for m in QUOTAS}, {m: batch['shortfalls'][m] for m in QUOTAS})
