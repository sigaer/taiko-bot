"""Compact Bot sheets and detailed, initially collapsed Viewer cards."""
from dataclasses import dataclass, replace
import re

from .batch_selection import DISPLAY_LIMIT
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

    @property
    def song_id(self):
        """The catalogue number players type to look a song up."""
        match = re.fullmatch(r'song:([1-9][0-9]*):course:[1-5]', self.chart_id)
        return match[1] if match else None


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


@dataclass(frozen=True)
class BotCard(ChartCard):
    done: bool = False  # achieved since the previous sheet; shown stamped and never delivered again
    progress: str | None = None  # a measurable advance on a goal that is still open
    rewarded: bool = False  # Makina paid for this chart when the scores were updated


@dataclass(frozen=True)
class BotSection(Section):
    more: int = 0  # achieved rows beyond the ones shown


@dataclass(frozen=True)
class BotSheet(Sheet):
    rewards: int = 0  # Makina practices paid at this score version

    @property
    def action_ids(self):
        return tuple(card.action_id for section in self.sections for card in section.cards if not card.done)


def _crown_goal(goal):
    return goal.removesuffix(' FC').removesuffix(' DF')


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
        line = f'{status} → {_crown_goal(goal)}'
    return BotCard(**_identity(action), lines=(line,))


def _done_card(action):
    """The achieved state alone: the open goal's right-hand side."""
    module, goal = action['module'], _text(action['goal'])
    if module == 'pb':
        line = f"{action['target']:,}"
    elif module == 'flag':
        line = goal.removeprefix('取得')
    elif module == 'specialist':
        line = goal.removeprefix('练习').partition(' · ')[0]
    else:
        line = _crown_goal(goal)
    return BotCard(**_identity(action), lines=(line,), done=True)


_MISSES = {'ng_cnt': '不可', 'ok_cnt+ng_cnt': '可与不可'}


def _progress(row):
    change = row['progress']
    before, after = change['before'], change['after']
    if change['measure'] == 'high_score':
        return f'比上次 +{after - before:,}'
    return f"{_MISSES[change['measure']]} {before} → {after}"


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


def project_bot(batch, *, paid=()):
    """Open goals of this batch, led in each module by what the previous sheet's plays achieved.

    `paid` holds the charts Makina rewarded at this score version. A module
    leads with at most as many achieved rows as it shows open ones, rewarded
    rows first; the rest are only counted.
    """
    recap = batch.get('recap') or ()
    advanced = {(row['action']['chart_id'], row['action']['module']): _progress(row)
                for row in recap if row['state'] == 'progressed'}
    achieved = {module: [] for module in QUOTAS}
    for row in recap:
        if row['state'] == 'achieved':
            action = row['action']
            achieved[action['module']].append(replace(_done_card(action), rewarded=action['chart_id'] in paid))
    sections = []
    for section in _sections(batch, _bot_card):
        done = sorted(achieved[section.module], key=lambda card: not card.rewarded)
        still_open = (replace(card, progress=advanced.get((card.chart_id, section.module))) for card in section.cards)
        sections.append(BotSection(section.module, (*done[:DISPLAY_LIMIT], *still_open),
                                   more=max(0, len(done) - DISPLAY_LIMIT)))
    return BotSheet(tuple(sections), rewards=len(paid))


def project_viewer(batch):
    """The collapsed sheet contains goals. Reasons are fetched only on expansion."""
    return ViewerSheet(_sections(batch, viewer_card), batch['batchId'],
                       *(batch.get(key) for key in ('sourcePublicationId', 'sourceSequence', 'fingerprint',
                                                    'generatedAt', 'catalogRevision', 'cohortRevision')))
