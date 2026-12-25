"""Select one fact-backed moment per reply. Only the delivery path records it."""
from dataclasses import dataclass
from datetime import datetime

from taiko_bot import goal_levels
from . import goal_suggestions, shared_experience, visits, voice
from .display_catalog import load_catalog
from .reward_weeks import SHANGHAI, WEEK

PAGES = ('主页', '结算', '聊聊', '适用目标', '共同经历')
RETURN_AFTER = 28 * voice.DAY


@dataclass(frozen=True, slots=True)
class Moment:
    priority: int
    scene: str
    facts: dict
    keys: tuple[str, ...] = ()
    record: shared_experience.Experience | None = None


def _milestone(item):
    if '一鸣惊人' in item.labels:
        scene, facts = 'debut', dict(debut=True)
    elif item.long_days:
        scene, facts = 'long', dict(days=item.long_days)
    elif item.crown == 'dondaful_combo':
        scene, facts = 'perfect', dict(perfect=True)
    elif item.crown == 'full_combo':
        scene, facts = 'crown', dict(combo=True)
    elif item.gold:
        scene, facts = 'gold', dict(gold=True)
    elif item.pb_delta:
        scene, facts = 'pb', dict(delta=f'{item.pb_delta:,}')
    elif item.goal:
        scene, facts = 'goal', dict(goal=True)
    elif item.crown == 'clear':
        scene, facts = 'clear', dict(clear=True)
    else:
        scene, facts = 'practice', dict(play=True)
    return Moment(item.priority, scene, facts, (*item.keys, f'anchor/{item.cursor}'), item)


def _choice_moments(state, choices, history, now, rows):
    week = state['cycle']['start']
    bonus = state.get('goal_bonus')
    bond = state['profile']['bond_level']
    # A stage reached only through lower thresholds is explained on the bond page, not celebrated as practice.
    if history.bond is not None and bond > history.bond and bond != state['profile'].get('bond_adjusted'):
        yield Moment(95, 'bond', dict(level=bond), (f'bond/{bond}',))
    if history.first:
        start, today = (datetime.fromtimestamp(t, SHANGHAI).date() for t in (history.first, now))
        if today.year > start.year and (today.month, today.day) == (start.month, start.day):
            yield Moment(95, 'anniversary', dict(years=today.year - start.year), (f'anniversary/{today.year}',))
    old = next((goal for goal in choices if history.last and goal.started <= history.last), None)
    if old and now - history.last >= RETURN_AFTER:
        yield Moment(85, 'return', dict(days=(now - history.last) // voice.DAY, old_target=old.number),
                     (f'return/{history.last}',))
    for item in rows:
        # Delayed sync still gets a turn. Its *source* date, never this clock,
        # will be used by the transcript and the image.
        if 0 <= now - item.observed_at <= WEEK:
            yield _milestone(item)
    if bonus:
        for name, scene in (('three_golds', 'trio'), ('three_levels', 'levels')):
            if name in bonus['extras'] and name in bonus['progress']['reached']:
                yield Moment(70, scene, {scene: True}, (f'weekly/{week}/{name}',))
    if not history.first:
        base = state['legacy'].get('baseline') or {}
        charts = (base.get('metrics') or {}).get('charts')
        coverage = (base.get('coverage') or {}).get('charts')
        if base.get('authoritative') and charts and coverage in ('complete', 'lower_bound'):
            yield Moment(65, 'legacy', dict(charts=charts, lower=coverage == 'lower_bound'), ('introduction',))
        else:
            yield Moment(65, 'hello', {}, ('introduction',))
    gold, missing = goal_suggestions.remaining(bonus)
    if gold and any(item.adds_gold for item in choices):
        yield Moment(63, 'last_gold', dict(two_golds=True))
    if len(missing) == 1 and any(item.adds_level for item in choices):
        yield Moment(62, 'last_level', dict(missing=goal_levels.LABELS[missing[0]]))
    if choices and choices[0].near:
        goal = choices[0]
        yield Moment(60, 'near', dict(gap=f'{goal.gap:,}', line='金合格线' if goal.passed else '普通目标'))
    if state['opportunities_used'] >= state['opportunities_limit']:
        yield Moment(55, 'full', dict(full=True))
    if rows and state['memories'] and rows[0].observed_at < now - WEEK:
        yield Moment(40, 'recall', dict(memory=True), _milestone(rows[0]).keys, rows[0])
    yield Moment(10, 'ordinary', {})


def _chat(topic, choices, rows):
    if topic == '休息':
        return Moment(0, 'rest', {})
    if topic == '热身':
        return Moment(0, 'warm', dict(target=True)) if choices else Moment(0, 'ordinary', {})
    if topic == '回忆':
        return Moment(0, 'recall', dict(memory=True), record=rows[0]) if rows else Moment(0, 'empty_memory', {})
    return Moment(0, 'chat', {})


def _main(conn, player, moments, history):
    # One bounded lookup for primary keys and companion facts. A replay of
    # the same material in the experiences page doesn't suppress a greeting.
    seen = visits.seen(conn, player, (k for moment in moments for k in moment.keys))
    recent_scenes = {voice.INDEX[key].scene for key, _ in history.copies[:2] if key in voice.INDEX}
    def usable(moment):
        if seen.intersection(moment.keys):
            return False
        return moment.keys or moment.scene == 'ordinary' or moment.scene not in recent_scenes
    return max((moment for moment in moments if usable(moment)), key=lambda moment: moment.priority), seen


def attach(conn, grant, state, page, topic, now):
    player = grant.player_id
    catalog = load_catalog(grant._songs)
    options, records = (), ()
    front = page in ('主页', '结算')
    history = visits.history(conn, player, now) if front or page == '聊聊' else None
    prior = history.last if front and history.last and now-history.last >= RETURN_AFTER else None
    rest = page == '聊聊' and topic != '热身'
    if page != '共同经历' and not rest:
        options = goal_suggestions.select(conn, grant, now, state['goal_bonus'], warmup=topic == '热身',
                                          single=page != '适用目标', prior=prior, catalog=catalog)
    if page in ('主页', '结算', '共同经历') or topic == '回忆':
        detailed = page == '共同经历'
        records = tuple(row for row in shared_experience.recent(
            conn, grant, now, limit=48 if detailed else 8, enrich=detailed, unseen=front) if row.chart in catalog)
    state['companion'] = dict(choices=options, records=records, source=grant.source, topic=topic,
                              credits=state.get('credits'),
                              has_scores=bool(grant.current.get('songs')))
    basis = dict(week=state['cycle']['start'], publication=grant.publication_id)
    if state.get('credits'):
        basis['rewards'] = state['credits']['ids']
    if page in ('适用目标', '共同经历'):
        state['visit_trace'] = dict(basis=basis)
        return
    seen = frozenset()
    if page == '聊聊':
        moment = _chat(topic, options, records)
    else:
        moments = tuple(_choice_moments(state, options, history, now, records))
        moment, seen = _main(conn, player, moments, history)
    line = voice.choose(moment.scene, moment.facts, state['profile']['bond_level'], now, history.copies)
    state['companion'].update(choices=options, moment=moment, reaction=line.say(moment.facts))
    # No raw scores, names or platform message contents in the receipt.
    basis.update(target=options[0].number if options else None, prior=history.last, first=history.first,
                 events=moment.record.event_ids if moment.record else ())
    keys = moment.keys
    # The weekly block is visible on these two pages too. Don't lead with
    # another celebration of those same credits on the next open.
    if page in ('主页', '结算') and state['goal_bonus']:
        weekly = tuple(f"weekly/{basis['week']}/{name}" for name in ('three_golds', 'three_levels')
                       if name in state['goal_bonus']['extras'])
        keys = tuple(key for key in dict.fromkeys((*keys, *weekly)) if key not in seen)
    state['visit_trace'] = dict(copy_id=line.id, events=keys, basis=basis)
