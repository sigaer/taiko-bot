"""Visible goals without a verified practice baseline remain on their acknowledged sheet."""

from taiko_bot.portfolio.store_queries import ready
from taiko_bot.portfolio.makina_display import card
from . import evidence, goal_rewards
from .weekly_budget import week_value


def is_sheet_goal(spec):
    return (spec.get('kind') == 'explore' or spec['category'] not in ('commission', 'discovery', 'replay'))


def missing(grant, batch, ids, week, conn, *, full=None):
    if not ids:
        return {}
    sheet = grant._batch.held_sheet()
    if not sheet or sheet['batchId'] != batch:
        raise ValueError('推荐清单已更新，请重新查看')
    selected = [a for a in sheet['displayActions'] if a['actionId'] in ids]
    if {a['actionId'] for a in selected} != set(ids):
        raise ValueError('送达目标不完整')
    observations = evidence.capture_many(grant, {a['chart_id'] for a in selected})
    slots = {}
    if conn and ready(conn, 'weekly_reward_budget'):
        if conn.execute('SELECT 1 FROM weekly_reward_budget WHERE player=? AND week=?', (grant.player_id, week)).fetchone():
            if full is None:
                policy, used, _ = week_value(conn, grant.player_id, week)
                full = used >= policy.opportunities
            slots = dict(conn.execute('SELECT chart,slot FROM weekly_reward_opportunity WHERE player=? AND week=?',
                                      (grant.player_id, week)))
    result = {}
    for action in selected:
        a = card(action)
        module, chart = a['module'], a['chartId']
        category = {'crown':'crown','pb':'score_growth','flag':'score_growth','specialist':'specialist'}[module]
        if a['kind'] == 'explore_chart':
            category = 'replay'
        spec = dict(category=category, behavior_category=category, predicate=dict(module=module,kind=a['kind'],
                    lifecycle=a['lifecycle']), kind=a['kind'], chart=chart, action=a, goal=a['goal'])
        version = action['evidence'].get('details', {}).get('factVersion')
        if version:
            spec['factVersion'] = version
        current = observations[chart]
        value, met, score = None, None, None
        if evidence._complete_counters(current):
            if module == 'crown':
                value = evidence.crown_stage(current)
            elif module in ('flag','pb'):
                value = evidence.goal_measurement(spec, current, 'best_score_rank' if module == 'flag' else 'high_score')
                score = evidence.goal_measurement(spec, current, 'high_score')
            if module != 'specialist':
                met = evidence._met(spec, current)
        reward = 'counted' if slots.get(chart) is not None else 'full' if full else 'open'
        result[a['actionId']] = (spec, dict(state='unknown' if chart in grant.eligible else 'invalid', display_only=True,
                                             current=value, met=met, score=score, reward=reward,
                                             gold=bool(met) and goal_rewards.standing(spec, current)))
    return result
