"""Compact Bot sheets and detailed, initially collapsed Viewer cards."""
from collections.abc import Mapping
from dataclasses import dataclass, replace
import re

from .batch_selection import DISPLAY_LIMIT
from .bot import COURSES
from .pb_targets import LABELS as PB_LABELS
from .contracts import QUOTAS
from taiko_bot import goal_levels
from taiko_bot.practice_status import golden, label, reached

__all__ = ['named', 'parse_request', 'player_name', 'project_bot', 'project_viewer', 'project_settlement',
           'render_image']
NAME_LIMIT = 32


def render_image(*args, **kwargs):
    # The read-only Viewer projection never loads the Bot's image renderer.
    from .sheet_image import render_image as render
    return render(*args, **kwargs)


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
    done: bool = False  # the goal stands achieved; shown stamped and never delivered again
    progress: str | None = None  # the standing of a held goal, printed beside its song ID
    level: str = ''  # one of the three goal levels; empty for a plain exploration
    golden: bool = False  # the achieved goal carries the gold stamp
    reference: bool = False  # Exclude unverified goals from completion counts independently of their text.


@dataclass(frozen=True)
class BotSection(Section):
    more: int = 0  # settlement records beyond the ones shown
    limit: int | None = None


@dataclass(frozen=True)
class BotSheet(Sheet):
    settlement: bool = False
    player: str = ''  # in-game name printed in the banner, so sheets in one chat can be told apart

    @property
    def action_ids(self):
        return () if self.settlement else tuple(card.action_id for section in self.sections for card in section.cards if not card.done)


def player_name(userdata):
    """The in-game name other score images show; empty when the scores carry none."""
    profile = userdata.get('profile') if isinstance(userdata, Mapping) else None
    if not isinstance(profile, Mapping):
        return ''
    costume = profile.get('gameCostume')
    name = (costume.get('mydon_name') if isinstance(costume, Mapping) else None) or profile.get('mydon_name')
    return _text(name)[:NAME_LIMIT] if isinstance(name, str) else ''


def named(sheet, name):
    return replace(sheet, player=name) if name else sheet


def _crown_goal(goal):
    return goal.removesuffix(' FC').removesuffix(' DF')


def _practice(action):
    original_label, _, original_stage = _text(action['goal']).removeprefix('练习').partition(' · ')
    if action.get('kind') == 'explore_chart':
        return '基础探索'
    label = {'train_burst': '爆发', 'train_stamina': '体力', 'train_speed': '手速',
             'train_accuracy': '精度', 'train_accuracy_power': '精度', 'train_rhythm': '节奏',
             'train_complex': '复合', 'train_high_speed_processing': '高速处理'}.get(action.get('kind'))
    if not label:
        label = original_label if original_label in ('爆发', '体力', '手速', '精度', '节奏', '复合', '高速处理') else '专项练习'
    fit = (action.get('evidence', {}).get('details') or {}).get('fit') or {}
    stage = fit.get('stage') or original_stage
    stage = stage if stage in ('巩固', '进阶', '挑战', '突破') else None
    return f'{label} · {stage}' if stage else label


def _grade(action):
    """The level Makina freezes for the same card. Its gold condition is on the practice page."""
    evidence = action.get('evidence') or {}
    facts = dict(kind=action.get('kind'), module=action['module'], target=action.get('target'),
                 trainingStage=((evidence.get('details') or {}).get('fit') or {}).get('stage'),
                 readiness=((evidence.get('b4') or {}).get('actionability') or {}).get('readiness'))
    return dict(level=goal_levels.LABELS[goal_levels.level(facts)]) if goal_levels.gold_condition(facts) else {}


def _bot_card(action):
    module = action['module']
    status, goal = _text(action['status']), _text(action['goal'])
    if module == 'pb':
        line = f"{action['currentScore']:,} → {action['target']:,}"
    elif module == 'flag':
        line = _badge_change(status, goal)
    elif module == 'specialist':
        line = _practice(action) + ' · 游玩1次'
    else:
        line = f'{status} → {_crown_goal(goal)}'
    return BotCard(**_identity(action), lines=(line,), **_grade(action))


def _done_card(action):
    """The achieved state alone: the open goal's right-hand side."""
    module, goal = action['module'], _text(action['goal'])
    if module == 'pb':
        line = f"{action['target']:,}"
    elif module == 'flag':
        line = goal.removeprefix('取得')
    elif module == 'specialist':
        line = _practice(action)
    else:
        line = _crown_goal(goal)
    return BotCard(**_identity(action), lines=(line,), done=True)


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
    fact = action.get('_standing')
    if fact is not None:
        if module in ('pb', 'flag'):
            current = fact.get('score')
        if module in ('flag', 'crown'):
            labels = _BADGES if module == 'flag' else _CROWNS
            value = fact.get('current')
            status = labels[value] if type(value) is int and 0 <= value < len(labels) else '待确认'
    if module in ('pb', 'flag') and current is None:
        status, lines = '待确认', (f'待确认 → {target:,}',)
    elif module in ('pb', 'flag'):
        gap = max(0, target - current)
        if module == 'pb':
            pb_label = PB_LABELS.get(action['kind'], '稳定')
            lines = (f'{current:,} → {pb_label} {target:,}', f'差 {gap:,}')
            if challenge is not None:
                lines += (f'可选挑战 {challenge:,}',)
        else:
            lines = (_badge_change(status, goal), f'分数线 {target:,} · 差 {gap:,}')
    elif module == 'specialist':
        training = _practice(action)
        stage = training.partition(' · ')[2] or None
        lines = (training,)
        status = '待游玩'
        goal = training
    else:
        lines = (f'{status} → {goal}',)
    if fact is not None and (reached(fact) or module == 'pb' and current is not None):
        status = label(action, fact)
        if reached(fact):
            lines = (f'{current:,} · {status}' if module == 'pb' else lines[0], goal if module == 'pb' else status)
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
    limits = batch.get('displayLimits') or {}
    groups = {module: [] for module in QUOTAS}
    for action in batch['displayActions']:
        module = action['module']
        if len(groups[module]) < limits.get(module, DISPLAY_LIMIT):
            groups[module].append(make_card(action))
    return tuple(Section(module, tuple(cards)) for module, cards in groups.items())


def project_bot(batch):
    """Project precisely the goals selected for this delivery in their frozen module order."""
    limits = batch.get('displayLimits') or {}
    return BotSheet(tuple(BotSection(s.module, s.cards,
                                    limit=limits.get(s.module, DISPLAY_LIMIT)) for s in _sections(batch, _bot_card)))


_BADGES = ('无徽章', '无徽章', '白粹', '铜粹', '银粹', '金雅', '粉雅', '紫雅', '极')
_CROWNS = ('未通关', '已通关', '已全连', '已全良')


def _sheet_progress(action, fact):
    """Describe the score on the song list. Makina explains reward eligibility on its own pages."""
    if fact.get('display_only') and fact.get('state') != 'invalid':
        return '当前达标' if fact.get('met') is True else None
    return label(action, fact)


def project_held(batch, facts, *, settlement=False, paid=()):
    """Keep the acknowledged order and goal. The native fact projection owns its standing.

    A goal the valid current score satisfies is shown achieved between rotations;
    rewards are still settled only when the player asks for the next sheet.
    """
    groups = {module: [] for module in QUOTAS}
    for action in batch['displayActions']:
        fact = facts.get(action['actionId'], {})
        done = reached(fact)
        if settlement and not done and fact.get('state') not in ('progressed', 'played'):
            continue
        card = _bot_card(action)
        current, module = fact.get('current'), action['module']
        line, = card.lines
        if module == 'pb':
            best = f'{current:,}' if type(current) is int else '待确认'
            line = f"{best} → {action['target']:,}"
        elif module in ('flag', 'crown'):
            labels = _BADGES if module == 'flag' else _CROWNS
            before = labels[current] if type(current) is int and 0 <= current < len(labels) else '待确认'
            line = before + ' → ' + line.partition(' → ')[2]
        elif done:
            line = _practice(action) + ' · 已游玩1次'
        invalid = fact.get('state') == 'invalid'
        groups[module].append(replace(card, lines=(line,), done=done, progress=_sheet_progress(action, fact),
                                      golden=golden(fact), level='' if invalid else card.level,
                                      reference=invalid or bool(fact.get('display_only'))))
    limits = batch.get('displayLimits') or {}
    return BotSheet(tuple(BotSection(module, tuple(cards if settlement else cards[:limits.get(module, DISPLAY_LIMIT)]))
                          for module, cards in groups.items()),
                    settlement=settlement)


def _progress_label(change):
    before, after = change['before'], change['after']
    if change['measure'] == 'high_score':
        return f'有进展 · 分数 +{after-before:,}'
    measure = {'ng_cnt': '不可', 'ok_cnt+ng_cnt': '可与不可'}[change['measure']]
    return f'有进展 · {measure} {before} → {after}'


def project_settlement(rows, *, paid=()):
    """Show achieved goals and measurable progress, without treating progress as completion."""
    groups = {module: [] for module in QUOTAS}
    for row in rows:
        action = row['action']
        if row['state'] == 'achieved':
            card = _done_card(action)
        elif row['state'] == 'progressed':
            card = replace(_bot_card(action), progress=_progress_label(row['progress']))
        else:
            continue
        groups[action['module']].append(card)
    for cards in groups.values():
        cards.sort(key=lambda card: not card.done)
    return BotSheet(tuple(BotSection(module, tuple(cards[:DISPLAY_LIMIT]), more=max(0, len(cards)-DISPLAY_LIMIT)) for module, cards in groups.items()),
                    settlement=True)


def project_viewer(batch):
    """Use the same visible actions and order as the Bot sheet."""
    sections = _sections(batch, viewer_card)
    return ViewerSheet(sections, batch['batchId'],
                       *(batch.get(key) for key in ('sourcePublicationId', 'sourceSequence', 'fingerprint',
                                                    'generatedAt', 'catalogRevision', 'cohortRevision')))
