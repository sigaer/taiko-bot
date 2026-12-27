"""Select one fact-backed moment per reply. Only the delivery path records it."""
from dataclasses import dataclass, replace
from datetime import datetime

from taiko_bot import goal_levels
from taiko_bot.portfolio.acceptance import digest
from . import chapters, goal_suggestions, shared_experience, story_book, visits, voice
from .presentation.safety import safe_name
from .release_calendar import ANCHOR, anniversary
from .reward_weeks import SHANGHAI, WEEK
from .shared_experience_query import earlier_weeks
from .voice_book.practice import PRACTICE_WEEKS

PAGES = ('主页', '结算', '聊聊', '适用目标', '共同经历')
RETURN_AFTER = 28 * voice.DAY


@dataclass(frozen=True, slots=True)
class Moment:
    priority: int
    scene: str
    facts: dict
    keys: tuple[str, ...] = ()
    record: shared_experience.Experience | None = None


# A month passes easily between two visits to a chart. She remarks on the wait itself from a season on.
LONG_AGO = 84
WEEK_MILESTONE = 6


def _milestone(item, catalog=None):
    if '一鸣惊人' in item.labels:
        scene, facts = 'debut', dict(debut=True)
    elif item.crown == 'dondaful_combo':
        scene, facts = 'perfect', dict(perfect=True)
    elif item.crown == 'full_combo':
        scene, facts = 'crown', dict(combo=True)
    elif item.long_days and item.long_days >= LONG_AGO:
        scene, facts = 'long', dict(days=item.long_days, gold=item.gold)
    elif item.gold and not item.standing_only:
        scene, facts = 'gold', dict(gold=True)
    elif item.pb_delta:
        scene, facts = voice.pb_scene(item.pb_before, item.pb_delta), dict(delta=f'{item.pb_delta:,}')
    elif item.goal and not item.standing_only:
        scene, facts = 'goal', dict(goal=True)
    elif item.crown == 'clear':
        scene, facts = 'clear', dict(clear=True)
    else:
        scene, facts = 'practice', dict(play=True)
    if item.self_chosen:
        facts['self_chosen'] = True
        if catalog and item.chart in catalog:
            facts['title'] = catalog[item.chart].name
    return Moment(item.priority, scene, facts, (*item.keys, f'anchor/{item.cursor}'), item)


def _open_goal(item, choices, catalog):
    """A new play beside a goal of the same chart that is still open. Nothing here says the attempt failed."""
    goal = next((goal for goal in choices if goal.chart == item.chart and not goal.passed), None)
    moment = _milestone(item, catalog)
    if item.self_chosen or not goal or moment.scene != 'practice':
        return moment
    gap = dict(gap=f'{goal.gap:,}', line='普通目标') if goal.gap else dict(target=True)
    return Moment(moment.priority, 'not_yet', dict(moment.facts, **gap), moment.keys, item)


def _level_up(state):
    """The level this very settlement reached. An old level is never announced as news."""
    profile, gained = state['profile'], (state.get('credits') or {}).get('exp', 0)
    if gained > profile['level_progress']:
        level = profile['level']
        return Moment(75, 'level_up', dict(level=level, top=profile['level_needed'] is None,
                                           milestone=f'level/{level}' in story_book.STORIES), (f'level/{level}',))


def _light_moments(state, choices, now, catalog):
    """Small talk for a visit without news. Dated ones are said once, the others take turns."""
    day = datetime.fromtimestamp(now, SHANGHAI)
    if holiday := voice.festival(now):
        yield Moment(30, 'festival', holiday, (f'festival/{day:%Y-%m-%d}',))
    charts = state.get('verified_charts', state['opportunities_used'])
    if state['profile'].get('habits', True) and state['profile']['bond_level'] >= 3 and 3 <= charts < state['opportunities_limit']:
        yield Moment(50, 'habit', dict(charts=charts), (f"habit/{state['cycle']['start'] // WEEK // 4}",))
    yield Moment(30, voice.season_scene(now), {}, (f'season/{day:%Y-%m}',))
    if scene := voice.time_scene(now):
        yield Moment(30, scene, {})
    if choices:
        goal = choices[0]
        gap = dict(gap=f'{goal.gap:,}', line='金合格线' if goal.passed else '普通目标') if goal.near else {}
        yield Moment(25, 'before_session', dict(gap, title=catalog[goal.chart].name))


def _choice_moments(state, choices, history, now, rows, catalog):
    week = state['cycle']['start']
    bonus = state.get('goal_bonus')
    bond = state['profile']['bond_level']
    # A stage reached only through lower thresholds is explained on the bond page, not celebrated as practice.
    if history.bond is not None and bond > history.bond and bond != state['profile'].get('bond_adjusted'):
        yield Moment(95, 'bond', dict(level=bond), (f'bond/{bond}',))
    if history.first:
        origin = state.get('companion', {}).get('origin')
        start, first_visit, today = (datetime.fromtimestamp(t, SHANGHAI).date()
                                     for t in (origin.at if origin else history.first, history.first, now))
        years = today.year - start.year
        if years > 0 and today == anniversary(start, years):
            yield Moment(95, 'anniversary', dict(years=years, from_record=start < first_visit),
                         (f'anniversary/{today.year}',))
    old = next((goal for goal in choices if history.last and goal.started <= history.last), None)
    if history.last and now - history.last >= RETURN_AFTER:
        facts = dict(days=(now - history.last) // voice.DAY)
        if old:
            facts['old_target'] = old.number
        yield Moment(85, 'return', facts, (f'return/{history.last}',))
    for item in rows:
        # Delayed sync still gets a turn. Its *source* date, never this clock,
        # will be used by the transcript and the image.
        if 0 <= now - item.observed_at <= WEEK:
            yield _open_goal(item, choices, catalog)
    if reached := _level_up(state):
        yield reached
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
    if gold and any(item.bonus >= 2 for item in choices):
        yield Moment(63, 'last_gold', dict(two_golds=True))
    if len(missing) == 1 and any(item.adds_level for item in choices):
        yield Moment(62, 'last_level', dict(missing=goal_levels.LABELS[missing[0]]))
    if choices and choices[0].rise and not choices[0].passed and choices[0].gap:
        goal = choices[0]
        yield Moment(61, 'attempts', dict(before=f'{goal.gap + goal.rise:,}', gap=f'{goal.gap:,}'),
                     (f'attempt/{goal.number}/{goal.gap}',))
    if choices and choices[0].near:
        goal = choices[0]
        yield Moment(60, 'near', dict(gap=f'{goal.gap:,}', line='金合格线' if goal.passed else '普通目标'))
    if state.get('verified_charts', state['opportunities_used']) >= state['opportunities_limit']:
        yield Moment(55, 'full', dict(full=True))
    if rows and state['memories'] and rows[0].observed_at < now - WEEK:
        yield Moment(40, 'recall', _memory_facts(rows[0], catalog, now), _milestone(rows[0]).keys, rows[0])
    yield from _light_moments(state, choices, now, catalog)
    yield Moment(10, 'ordinary', {})


def _memory_facts(item, catalog, now):
    """A month is only worth naming once it is a while ago. The last two weeks are 'recent' instead."""
    facts = dict(memory=True, title=catalog[item.chart].name)
    if item.occurred_at:
        when, today = (datetime.fromtimestamp(t, SHANGHAI) for t in (item.occurred_at, now))
        days = (today.date() - when.date()).days
        if 0 <= days <= 14:
            return dict(facts, recent={0: '今天', 1: '昨天'}.get(days, '前几天' if days < 7 else '这两周里'))
        facts['when'] = f'{when.year} 年 {when.month} 月'
    return facts


def _chat(topic, choices, rows, catalog, now):
    if topic == '休息':
        return Moment(0, 'rest', {})
    if topic == '热身':
        return Moment(0, 'warm', dict(target=True)) if choices else Moment(0, 'ordinary', {})
    if topic == '回忆':
        return Moment(0, 'recall', _memory_facts(rows[0], catalog, now), record=rows[0]) if rows else Moment(0, 'empty_memory', {})
    return Moment(0, 'chat', {})


def _family(scene):
    return 'time' if scene.startswith('time_') else scene


def _main(conn, player, moments, history, fresh_plays):
    # One bounded lookup for primary keys and companion facts. A replay of
    # the same material in the experiences page doesn't suppress a greeting.
    seen = visits.seen(conn, player, (k for moment in moments for k in moment.keys))
    recent = {_family(voice.INDEX[key].scene) for key, _ in history.copies[:3] if key in voice.INDEX}
    def usable(moment):
        if seen.intersection(moment.keys):
            return False
        return moment.keys or moment.scene == 'ordinary' or _family(moment.scene) not in recent
    ready = [moment for moment in moments if usable(moment)]
    # A leftover from an earlier settlement, or an old play that only arrived now, waits behind the fresh ones.
    records = [moment.record for moment in ready if moment.record and moment.scene != 'recall']
    fresh = [item for item in records if item.play_id in fresh_plays]
    news = shared_experience.headline(fresh or records)
    ready = [moment for moment in ready if not moment.record or moment.scene == 'recall' or moment.record in news]
    main = max(ready, key=lambda moment: moment.priority)
    # After a failed send the reward transaction has already committed. The still unseen play
    # remains eligible, with its own date and without a second 'new play' or payment notice.
    pending = any(item.play_id and item.observed_at >= (history.last or 0) for item in news)
    if (fresh or pending) and not main.record:
        # A level-up can lead the reply while the chart and PB still belong to this settlement.
        # Do not pair a score-gap remark about the next suggestion with the chart just played.
        play = max((m for m in ready if m.record in news), key=lambda m: m.priority)
        if main.scene in ('bond', 'anniversary', 'return', 'level_up', 'levels', 'trio', 'hello', 'legacy'):
            main = replace(main, record=play.record, keys=(*main.keys, *play.keys))
        else:
            main = play
    return main, seen


def _practice_weeks(conn, grant, state, moment, now):
    """Use an ordinary play's turn, leaving every breakthrough and milestone intact."""
    item = moment.record
    if (moment.scene not in ('practice', 'not_yet') or not item or not item.plain_practice
            or item.play_week != state['cycle']['start'] or not state['profile'].get('habits', True)):
        return moment
    # The chart is recognised only once. If a batch brings several charts
    # to the threshold together, reopening must not read out a whole list.
    # Both keys and the play share one reservation and one confirmed send.
    key = f'practice-weeks/{WEEK_MILESTONE}/' + digest([item.chart])
    turn = f'weekly/{item.play_week}/practice_weeks'
    if visits.seen(conn, grant.player_id, (key, turn)):
        return moment
    support = earlier_weeks(conn, grant, now, item, WEEK_MILESTONE - 1)
    if not support:
        return moment
    return replace(moment, scene='practice', facts=dict(play=True, weeks=WEEK_MILESTONE),
                   keys=(*moment.keys, key, turn), record=replace(item, support_ids=support))


def attach(conn, grant, state, page, topic, now):
    player = grant.player_id
    fresh_plays = state.pop('fresh_plays', ())
    catalog = grant.display_charts
    options, records = (), ()
    front = page in ('主页', '结算')
    history = visits.history(conn, player, now) if front or page == '聊聊' else None
    prior = history.last if front and history.last and now-history.last >= RETURN_AFTER else None
    rest = page == '聊聊' and topic != '热身'
    if page != '共同经历' and not rest:
        options = goal_suggestions.select(conn, grant, now, state['goal_bonus'], warmup=topic == '热身',
                                          single=page != '适用目标', prior=prior, catalog=catalog,
                                          preferences=state.get('preferences'))
    if page in ('主页', '结算', '共同经历') or topic == '回忆':
        detailed = page == '共同经历'
        # One sync can record many repairs after today's plays, so the newest play needs more than the last few rows.
        records = shared_experience.newest_first(row for row in shared_experience.recent(
            conn, grant, now, limit=8 if front else 48, enrich=detailed, unseen=front,
            check_gaps=True) if row.chart in catalog)
    # Withhold even the clock, practice shortcut and celebration aliases
    # until the missing publication can rule out a reset. Confirmed credits
    # are still shown, and the timeline retains the individual references.
    waiting = () if page == '共同经历' else tuple(item for item in records if item.pending_history)
    if waiting:
        records = tuple(item for item in records if not item.pending_history)
    state['companion'] = dict(choices=options, records=records, source=grant.source, topic=topic,
                              pending_history=front and bool(waiting),
                              origin=chapters.origin(conn, player, now) if front else None,
                              credits=state.get('credits'), reason=getattr(options, 'reason', ''),
                              self_practice=now >= ANCHOR and grant.source in ('wahlap', 'hiroba'),
                              practised=bool(state['opportunities_used'] or records or state['profile'].get('exp')),
                              has_scores=bool(grant.current.get('songs')))
    if 'verified_charts' in state and state.get('settled'):
        # Nominal slot growth is immutable. This play can change actual
        # progress by a different amount, including with no new slot.
        state['companion']['verified_growth'] = state['cycle']['normalized_growth']
    basis = dict(week=state['cycle']['start'], publication=grant.publication_id)
    if front and waiting:
        basis['pending_events'] = tuple(item.event_ids for item in waiting)
    if state.get('credits'):
        basis['rewards'] = state['credits']['ids']
    if page in ('适用目标', '共同经历'):
        state['visit_trace'] = dict(basis=basis)
        return
    seen = frozenset()
    if page == '聊聊':
        moment = _chat(topic, options, records, catalog, now)
    else:
        moments = tuple(_choice_moments(state, options, history, now, records, catalog))
        moment, seen = _main(conn, player, moments, history, fresh_plays)
        moment = _practice_weeks(conn, grant, state, moment, now)
    if front and not options and state['companion']['self_practice'] and moment.record:
        from .practice_choices import shortcut
        state['companion']['quick_play'] = shortcut(conn, grant, moment.record, now)
    # A chosen name is offered to the lines that can use it. It never becomes part of the evidence.
    facts = dict(moment.facts, name=safe_name(state['profile'].get('nickname') or ''))
    only = tuple(line.id for line in PRACTICE_WEEKS) if moment.scene == 'practice' and 'weeks' in moment.facts else ()
    line = voice.choose(moment.scene, facts, state['profile']['bond_level'], now, history.copies, only=only)
    state['companion'].update(choices=options, moment=moment, reaction=line.say(facts))
    # No raw scores, names or platform message contents in the receipt.
    basis.update(target=options[0].number if options else None, prior=history.last, first=history.first,
                 events=(*moment.record.event_ids, *moment.record.support_ids) if moment.record else ())
    keys = moment.keys
    # The weekly block is visible on these two pages too. Don't lead with
    # another celebration of those same credits on the next open.
    if page in ('主页', '结算') and state['goal_bonus']:
        weekly = tuple(f"weekly/{basis['week']}/{name}" for name in ('three_golds', 'three_levels')
                       if name in state['goal_bonus']['extras'])
        keys = tuple(key for key in dict.fromkeys((*keys, *weekly)) if key not in seen)
    state['visit_trace'] = dict(copy_id=line.id, events=keys, basis=basis)
