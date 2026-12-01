"""Compact Bot sheets and detailed, initially collapsed Viewer cards."""
from dataclasses import dataclass
import re

from .bot import COURSES
from .contracts import QUOTAS
from .sheet_image import render_image

__all__ = ['parse_request', 'project_bot', 'project_viewer', 'render_image']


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


def _identity(action):
    return dict(action_id=action['actionId'], chart_id=action['chart_id'], title=_text(action['title']),
                difficulty=COURSES[action['course']], stars=action['stars'])


def _badge_change(status, goal):
    return f'{status.partition("，")[0]} → {goal.removeprefix("取得")}'


def _bot_card(action):
    module = action['module']
    status, goal = _text(action['status']), _text(action['goal'])
    if module == 'pb':
        line = f"{action['currentScore']:,} → {action['target']:,}"
    elif module == 'flag':
        line = _badge_change(status, goal)
    elif module == 'specialist':
        direction = goal.removeprefix('练习').partition(' · ')[0]
        line = f'{direction} · 游玩1次'
    else:
        line = f'{status} → {goal.removesuffix(" FC").removesuffix(" DF")}'
    return ChartCard(**_identity(action), lines=(line,))


@dataclass(frozen=True)
class ViewerCard(ChartCard):
    module: str
    kind: str
    status: str
    goal: str
    current_score: int | None
    target: int | None
    score_gap: int | None
    challenge: int | None
    training_stage: str | None


def viewer_card(action):
    module = action['module']
    status, goal = _text(action['status']), _text(action['goal'])
    current, target = action.get('currentScore'), action.get('target')
    challenge = action.get('challenge')
    stage = None
    gap = None
    if module in ('pb', 'flag'):
        gap = target - current
        if module == 'pb':
            lines = (f'{current:,} → 稳定 {target:,}', f'差 {gap:,}')
            if challenge is not None:
                lines += (f'可选挑战 {challenge:,}',)
        else:
            lines = (_badge_change(status, goal), f'分数线 {target:,} · 差 {gap:,}')
    elif module == 'specialist':
        training = goal.removeprefix('练习')
        stage = training.partition(' · ')[2] or None
        lines = (training,)
    else:
        lines = (f'{status} → {goal}',)
    return ViewerCard(**_identity(action), lines=lines, module=module, kind=action['kind'],
                      status=status, goal=goal, current_score=current, target=target, score_gap=gap,
                      challenge=challenge, training_stage=stage)


@dataclass(frozen=True)
class ViewerSheet(Sheet):
    batch_id: str
    source_publication_id: str | None = None
    source_sequence: int | None = None
    fingerprint: str | None = None
    generated_at: str | None = None
    catalog_revision: str | None = None
    cohort_revision: str | None = None


def _sections(batch, make_card):
    groups = {module: [] for module in QUOTAS}
    for action in batch['displayActions']:
        groups[action['module']].append(make_card(action))
    return tuple(Section(module, tuple(cards)) for module, cards in groups.items())


def project_bot(batch):
    return Sheet(_sections(batch, _bot_card))


def project_viewer(batch):
    """The collapsed sheet contains goals. Reasons are fetched only on expansion."""
    return ViewerSheet(_sections(batch, viewer_card), batch['batchId'],
                       *(batch.get(key) for key in ('sourcePublicationId', 'sourceSequence', 'fingerprint',
                                                    'generatedAt', 'catalogRevision', 'cohortRevision')))
