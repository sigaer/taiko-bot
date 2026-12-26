"""Player-facing standing of a delivered goal, read from its domain fact.

The fact comes from the Makina fact projection: `state` is what the verified
history proves, `met` is whether the valid current score satisfies the frozen
goal, `score` is the valid current best. Nothing here compares a score with a
threshold again, and a standing is never a completion fact or a reward entitlement.
"""

REACHED = '已达成目标'
GOLDEN = '已达成 · 金合格'
INVALID = '目标已失效'
ADVANCED = '有进展'
REFERENCE = '仅供参考'
REFERENCE_MET = '当前达标 · 仅供参考'
_OPEN = dict(pending='待游玩', played='已游玩 · 尚未达成')


def reached(fact):
    """The goal stands achieved: proven by history, or satisfied by the valid current score."""
    return (not fact.get('display_only') and fact.get('state') != 'invalid'
            and (fact.get('state') == 'achieved' or fact.get('met') is True))


def golden(fact):
    return reached(fact) and fact.get('gold') is True


def closed(action, fact):
    """Percent of the score gap frozen at delivery that the valid current best has closed."""
    start, target, score = fact.get('start'), action.get('target'), fact.get('score')
    if type(start) is not int:  # no frozen baseline yet: the score printed on the delivered card
        start = action.get('currentScore')
    if (action.get('module') not in ('pb', 'flag') or any(type(v) is not int for v in (start, target, score))
            or not 0 <= start < target or score <= start):
        return None
    return min(99, (score - start) * 100 // (target - start))


def label(action, fact):
    state = fact.get('state', 'unknown')
    if state == 'invalid':
        return INVALID
    if fact.get('display_only'):
        return REFERENCE_MET if fact.get('met') is True else REFERENCE
    if reached(fact):
        return GOLDEN if golden(fact) else REACHED
    share = closed(action, fact)
    if share:
        return f'{ADVANCED} · 完成 {share}%'
    if state == 'progressed':
        return ADVANCED
    return _OPEN.get(state, '继续练习')


def current_values(actions, observations):
    """Goals with no Makina baseline: the standing of the authorized current score alone."""
    from taiko_bot.makina.evidence import _met, crown_stage, goal_measurement
    from taiko_bot.makina.goal_rewards import on_line
    values = {}
    for action in actions:
        item = observations[action['chart_id']]
        if item['state'] != 'present':
            continue
        module = action['module']
        spec = dict(predicate=action)
        version = ((action.get('evidence') or {}).get('details') or {}).get('factVersion')
        if version:
            spec['factVersion'] = version
        met = score = None
        if module == 'crown':
            current = crown_stage(item)
        else:
            field = {'pb': 'high_score', 'flag': 'best_score_rank'}.get(module)
            current = goal_measurement(spec, item, field) if field else None
            score = goal_measurement(spec, item, 'high_score') if field else None
        if current is not None:
            if module != 'specialist':
                met = _met(spec, item)
            values[action['actionId']] = dict(state='unknown', current=current, met=met, score=score,
                                              gold=bool(met) and on_line(dict(spec, category=module, action=action), item))
    return values
