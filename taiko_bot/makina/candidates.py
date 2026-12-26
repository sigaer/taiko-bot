"""Issue chart-level opportunities using native observations and displayed contracts."""
from collections import Counter

from taiko_bot.portfolio.acceptance import digest

from taiko_bot.portfolio.crown import FIELDS as CROWN_FIELDS
from .evidence import accept_reason, capture_many, crown_stage, known_unplayed


_BEHAVIORS = {'pb': 'score_growth', 'flag': 'score_growth', 'specialist': 'specialist', 'crown': 'crown'}
_STAGES = {'巩固': 'basic', '进阶': 'progress', '挑战': 'challenge'}
UNCERTAIN_SHELF = '曲库可用性暂时无法确认'
# Covers every issued slot and alternatives even when all other tracks reserve
# disjoint families. This bounds transaction-time selection on large libraries.
_FAMILY_POOL_LIMIT = 48


def _spec(item, category, kind, title, family, goal, predicate=None, action=None, before=None, after=None):
    return dict(category=category, kind=kind, chart=item['chart'], raw_chart=item.get('rawChart'), title=title, family=family,
                before=before, after=after, action=action, goal=goal, predicate=predicate,
                source=item['source'], behavior_category=_BEHAVIORS[action['module']] if category == 'commission' else category)


def action_statuses(grant, actions):
    actions = [a for a in actions if a]
    if hasattr(grant, 'action_statuses'):
        return grant.action_statuses(actions)
    return {digest(a): grant.action_status(a) for a in actions}


def _display_contract(card, grant, statuses):
    if ((card.get('publicationId'), card.get('sequence'), card.get('fingerprint'))
            != (grant.publication_id, grant.sequence, grant.fingerprint)):
        return None
    module = card.get('module')
    if (module not in _BEHAVIORS or not all(card.get(k) for k in ('actionId', 'batchId', 'chartId', 'kind', 'goal'))
            or card['chartId'] not in grant.eligible
            or not isinstance(card.get('catalogRevision'), str) or not card['catalogRevision']
            or statuses[digest(card)] != 'available'):
        return None
    stage = card.get('trainingStage')
    if module == 'specialist':
        if card['kind'] == 'explore_chart':
            lifecycle = card.get('lifecycle') or {}
            if (stage is None and card.get('target') is None and card.get('challenge') is None
                    and card.get('readiness') is None and not lifecycle.get('field')
                    and lifecycle.get('threshold') is None):
                return 'explore'
            return None
        return _STAGES.get(stage)
    predicate = card.get('lifecycle') or {}
    field, threshold = predicate.get('field'), predicate.get('threshold')
    if type(threshold) is not int or threshold < 1:
        return None
    if module == 'crown':
        if card['kind'] in CROWN_FIELDS and CROWN_FIELDS[card['kind']] == field and threshold == 1:
            return 'milestone'
    elif module == 'flag':
        if field == 'best_score_rank' and 2 <= threshold <= 8 and type(card.get('target')) is int:
            return 'flag'
    elif module == 'pb' and field == 'high_score' and threshold == card.get('target'):
        return 'pb'
    return None


def _commission_kind(action):
    if action.get('readiness') == 'reasonable_stretch' or action.get('trainingStage') == '挑战':
        return 'stretch'
    if action.get('trainingStage') == '巩固' or action.get('readiness') == 'ready_now':
        return 'daily'
    return 'growth'


def list_candidates(grant, *, cards=None, observations=None, fact_version=None):
    # Owner orders cards as displayed. The frozen goal and lifecycle travel
    # together, including after its batch is rotated away.
    cards = tuple(grant.actions() if cards is None else cards)
    statuses = action_statuses(grant, cards)
    kinds = {digest(card): _display_contract(card, grant, statuses) for card in cards}
    cards = tuple(card for card in cards if kinds[digest(card)])
    displayed = {c['chartId'] for c in cards}
    charts = grant.eligible.intersection(displayed)
    chart_cards = {chart: next(card for card in cards if card['chartId'] == chart) for chart in charts}
    observations = capture_many(grant, charts) if observations is None else observations
    families = {c['chartId'].partition(':course:')[0]: c['family'] for c in cards if c.get('family')}
    pool, counts, seen = [], Counter(), set()

    def offer(item, spec):
        if fact_version:
            spec['factVersion'] = fact_version
        key = (spec['category'], spec['kind'], spec['action']['actionId'])
        if key in seen or counts[key[:2]] >= _FAMILY_POOL_LIMIT or accept_reason(spec, item):
            return
        pool.append(spec)
        seen.add(key)
        counts[key[:2]] += 1

    for card in cards:
        kind = kinds[digest(card)]
        item = observations.get(card.get('chartId'))
        if not kind or item is None:
            continue
        module = card['module']
        predicate = {key: card[key] for key in ('module', 'kind', 'lifecycle')}
        title = card.get('title') or grant.titles[item['chart']]
        family = card.get('family') or item['chart'].partition(':course:')[0]
        before = crown_stage(item) if module == 'crown' else None
        after = tuple(CROWN_FIELDS).index(card['kind']) + 1 if module == 'crown' else None
        if module == 'crown' and (before is None or before >= after):
            continue
        args = (title, family, card['goal'], predicate, card)
        if kind == 'explore':
            # An attendance goal has no diagnosis, first-play or growth claim.
            offer(item, _spec(item, 'replay', kind, *args))
            continue
        offer(item, _spec(item, _BEHAVIORS[module], kind, *args, before, after))
        offer(item, _spec(item, 'commission', _commission_kind(card), *args, before, after))

    for chart in sorted(charts):
        item = observations[chart]
        if item['state'] != 'present':
            continue
        card = chart_cards[chart]
        if card['kind'] == 'explore_chart':
            continue
        title = card['title']
        song = chart.partition(':course:')[0]
        family = families.get(song) or song
        if known_unplayed(item):
            offer(item, _spec(item, 'discovery', 'first', title, family, '首次游玩这张推荐谱面', action=card))
            continue
        offer(item, _spec(item, 'replay', 'play', title, family, '再游玩一次这张推荐谱面', action=card))
    return pool


def invalid_reason(candidate, grant, statuses=None):
    uncertain = candidate['chart'] in getattr(grant, 'uncertain_charts', ())
    if not uncertain and candidate['chart'] not in grant.eligible:
        return '谱面已下架'
    raw_chart = grant.raw_chart_ids.get(candidate['chart'])
    if raw_chart and candidate.get('raw_chart') and raw_chart != candidate['raw_chart']:
        return '谱面来源标识已变化'
    source = grant.lineage[0]
    if source in ('wahlap', 'hiroba', 'manual') and source != candidate['source']:
        return '证据来源已变更'
    action = candidate.get('action')
    if action:
        status = grant.action_status(action) if statuses is None else statuses[digest(action)]
        if status == 'revoked':
            return '原推荐动作已撤销'
        if status != 'available':
            return '原推荐批次或动作授权记录缺失'
    return UNCERTAIN_SHELF if uncertain else None
