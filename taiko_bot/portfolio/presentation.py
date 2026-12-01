"""Public projection shared by the Bot image and authorized read-only clients."""
from dataclasses import dataclass
import re

from .bot import COURSES
from .contracts import QUOTAS
from .sheet_image import render_image

__all__ = ['parse_request', 'project', 'render_image']


@dataclass(frozen=True)
class ChartCard:
    action_id: str
    chart_id: str
    title: str
    difficulty: str
    stars: int
    lines: tuple[str, ...]


@dataclass(frozen=True)
class Section:
    module: str
    cards: tuple[ChartCard, ...]


@dataclass(frozen=True)
class Sheet:
    sections: tuple[Section, ...]

    @property
    def action_ids(self):
        return tuple(card.action_id for section in self.sections for card in section.cards)


def parse_request(text, aliases):
    """Match unified controls; single-dimension and target requests pass to V1."""
    match = re.fullmatch(rf'(?:{aliases})\s*(换一批|刷新)?', text.strip(), re.IGNORECASE)
    return {None: 'query', '换一批': 'rotate', '刷新': 'query'}[match[1]] if match else None


def _text(value):
    return re.sub(r'[\x00-\x1f\x7f]', ' ', str(value)).strip()


def _lines(action):
    module = action['module']
    status, goal = _text(action['status']), _text(action['goal'])
    if module == 'specialist':
        direction, _, stage = goal.removeprefix('练习').partition(' · ')
        stage = '进阶' if stage in ('突破', '挑战') else stage
        return (' · '.join(filter(None, (direction, stage))),)
    if module == 'crown':
        return (f'{status} → {goal}',)

    target, current = action['target'], action['currentScore']
    gap = f'差 {target - current:,}'
    if module == 'flag':
        badge = status.partition('，')[0]
        return (f'{badge} → {goal.removeprefix("取得")}', f'分数线 {target:,} · {gap}')
    challenge = action.get('challenge')
    if challenge is not None:
        gap += f' · 可选挑战 {challenge:,}'
    return (f'PB {current:,} → 稳定 {target:,}', gap)


def project(batch):
    groups = {module: [] for module in QUOTAS}
    for action in batch['displayActions']:
        card = ChartCard(action['actionId'], action['chart_id'], _text(action['title']),
                         COURSES[action['course']], action['stars'], _lines(action))
        groups[action['module']].append(card)
    return Sheet(tuple(Section(module, tuple(cards)) for module, cards in groups.items()))
