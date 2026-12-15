"""Freeze chart difficulty and explicitly verified PB alternatives in the R3 pool."""
from math import isfinite

from taiko_bot.recommendation_pilot.actionability import target_hash, verified_target
from .inputs import action_id
from . import pb_targets

VERSION = 'intensity/4'
PB_CHALLENGE = pb_targets.CHALLENGE


def _challenge(row):
    """Bind the independently evaluated challenge to its own immutable completion rule."""
    target = row.get('challenge')
    if row['kind'] != 'stable_pb' or type(target) is not int:
        return None
    evidence = row['evidence']
    details = evidence['details']
    verdict = details.get('challengeB4') or {}
    b4 = evidence.get('b4') or {}
    original = b4.get('action') or {}
    model = (details.get('models') or {}).get('V1') or {}
    stable, upper = model.get('stable'), model.get('pb')
    # The B4 hash identifies the scoring metadata. The TJA hash binds the structure separately.
    if (verdict.get('readiness') not in ('ready_now', 'reasonable_stretch')
            or (b4.get('actionability') or {}).get('readiness') != 'ready_now'
            or original.get('intent') != 'score_improvement' or original.get('subtype') != 'score_target'
            or b4.get('familyId') != row['family']
            or original.get('canonicalChartId') != row['chart_id']
            or original.get('target_score') != row['target']
            or not verified_target(b4)
            or not original.get('sourceHash') or not details.get('chartSourceHash')
            or not details.get('b4ValidUntil')
            or not all(type(x) is int for x in (stable, upper, row.get('currentScore'),
                                                row['target'], details.get('scoreCeiling')))
            or not 0 < row['currentScore'] < row['target'] < target <= upper <= details['scoreCeiling']
            or not row['target'] <= stable <= upper
            or (target > stable) != (verdict['readiness'] == 'reasonable_stretch')
            or target * 100 > stable * 102):
        return None
    scope = dict(original, target_score=target)
    scope['targetHash'] = target_hash(scope)
    bound = dict(b4, action=scope, actionability=verdict)
    if not verified_target(bound):
        return None
    reason = (f'个人预测支持尝试高于稳定估分 {target - stable:,} 分的挑战目标。' if target > stable
              else f"个人预测支持在稳定估分内挑战比当前 PB 高 {target - row['currentScore']:,} 分的目标。")
    facts = dict(details, classification=dict(group='B', reason=reason, readiness=verdict['readiness'],
                                              contractRef='B4/Worth-Improving'))
    pb_targets.rebind_cohort(facts, row['currentScore'], target)
    for name in ('challengeB4', 'challengeModel', 'stableSource'):
        facts.pop(name, None)
    alt = dict(row, kind=PB_CHALLENGE, pbBaseId=row['actionId'], goal=f'挑战 {target:,} 分', reason=reason,
               lifecycle=dict(field='high_score', threshold=target), target=target, challenge=None,
               evidence=dict(evidence, details=facts, b4=bound, confidence='中',
                             summary='已单独核验本谱挑战分数线'))
    alt['actionId'] = action_id(alt)
    return alt


def bind(pool, song_map, structures, *, checks=None, as_of=None):
    """Use the exact V2 dataset already bound to the generating player profile."""
    rows, variants = [], []
    for a in pool:
        cid = a['chart_id']
        entry = structures.get(cid)
        chart = song_map.get((int(cid.split(':')[1]), a['course']))
        row = dict(a, mainConstant=None)
        if (entry and chart and entry.get('sourceHash') and chart.total_notes > 0
                and chart.total_notes == entry.get('notes')
                and entry.get('sourceHash') == a['evidence']['details'].get('chartSourceHash')
                and isfinite(chart.main_constant) and chart.main_constant > 0):
            row = dict(a, mainConstant=chart.main_constant, totalNotes=chart.total_notes)
        rows.append(row)
        if row['module'] != 'pb' or row['kind'] != 'stable_pb':
            continue
        if row['mainConstant'] and (alt := _challenge(row)):
            if alt['target'] - row['currentScore'] <= .12 * row['evidence']['details']['scoreCeiling']:
                variants.append(alt)
        if checks is not None:
            variants.extend(pb_targets.alternatives(row, checks.get(cid), as_of))
    return rows + variants
