"""Issue chart-level opportunities using native observations and displayed contracts."""
from collections import Counter

from taiko_bot.portfolio.crown import FIELDS as CROWN_FIELDS
from taiko_bot.portfolio.outcomes import row_chart_id
from .evidence import accept_reason, capture_many, crown_stage, known_unplayed


_BEHAVIORS = {'pb': 'score_growth', 'flag': 'score_growth', 'specialist': 'specialist', 'crown': 'crown'}
_STAGES = {'巩固': 'basic', '进阶': 'progress', '挑战': 'challenge'}
_CROWN_GOALS = ('通关 CLEAR', '全连 FC', '全良 DF')
# Covers every issued slot and alternatives even when all other tracks reserve
# disjoint families. This bounds transaction-time selection on large libraries.
_FAMILY_POOL_LIMIT = 48


def _spec(item, category, kind, title, family, goal, predicate=None, action=None, before=None, after=None):
    return dict(category=category, kind=kind, chart=item['chart'], raw_chart=item.get('rawChart'), title=title, family=family,
                before=before, after=after, action=action, goal=goal, predicate=predicate,
                source=item['source'], behavior_category=_BEHAVIORS[action['module']] if action else category)


def _display_contract(card, grant):
    if ((card.get('publicationId'), card.get('sequence'), card.get('fingerprint'), card.get('catalogRevision'))
            != (grant.publication_id, grant.sequence, grant.fingerprint, grant.catalog_revision)):
        return None
    module = card.get('module')
    if (module not in _BEHAVIORS or not all(card.get(k) for k in ('actionId', 'batchId', 'chartId', 'kind', 'goal'))
            or card['chartId'] not in grant.eligible):
        return None
    stage = card.get('trainingStage')
    if module == 'specialist':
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


def list_candidates(grant):
    # Owner orders cards as displayed. The frozen goal and lifecycle travel
    # together, including after its batch is rotated away.
    cards = grant.actions()
    displayed = {c['chartId'] for c in cards}
    charts = grant.eligible.intersection(displayed.union(row_chart_id(row) for row in grant.current['songs']))
    observations = capture_many(grant, charts)
    families = {c['chartId'].partition(':course:')[0]: c['family'] for c in cards if c.get('family')}
    pool, counts, seen = [], Counter(), set()

    def offer(item, spec):
        key = (spec['category'], spec['kind'], spec['family'])
        if key in seen or counts[key[:2]] >= _FAMILY_POOL_LIMIT or accept_reason(spec, item):
            return
        pool.append(spec)
        seen.add(key)
        counts[key[:2]] += 1

    for card in cards:
        kind = _display_contract(card, grant)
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
        offer(item, _spec(item, _BEHAVIORS[module], kind, *args, before, after))
        offer(item, _spec(item, 'commission', _commission_kind(card), *args, before, after))

    for chart in sorted(charts, key=lambda cid: (cid in displayed, cid)):
        item = observations[chart]
        if item['state'] != 'present':
            continue
        title = grant.titles.get(chart) or chart
        song = chart.partition(':course:')[0]
        family = families.get(song) or song
        if known_unplayed(item):
            offer(item, _spec(item, 'discovery', 'first', title, family, '首次游玩这张谱面'))
            continue
        offer(item, _spec(item, 'replay', 'play', title, family, '再游玩一次这张谱面'))
        score = item['record'].get('high_score')
        if type(score) is int and score > 0:
            predicate = dict(module='pb', kind='pb', lifecycle=dict(field='high_score', threshold=score + 1))
            offer(item, _spec(item, 'score_growth', 'pb', title, family, f'超过个人纪录 {score:,} 分', predicate))
        stage = crown_stage(item)
        if stage is not None and stage < 3:
            kind, field = list(CROWN_FIELDS.items())[stage]
            predicate = dict(module='crown', kind=kind, lifecycle=dict(field=field, threshold=1))
            offer(item, _spec(item, 'crown', 'milestone', title, family, f'取得{_CROWN_GOALS[stage]}',
                              predicate, before=stage, after=stage + 1))
    return pool


def invalid_reason(candidate, grant):
    if candidate['chart'] not in grant.eligible:
        return '谱面已下架'
    source = grant.lineage[0]
    if source in ('wahlap', 'hiroba', 'manual') and source != candidate['source']:
        return '证据来源已变更'
    action = candidate.get('action')
    if action:
        status = grant.action_status(action)
        if status == 'revoked':
            return '原推荐动作已撤销'
        if status != 'available':
            return '原推荐批次或动作授权记录缺失'
    return None
