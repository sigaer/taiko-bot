"""Plan concrete score thresholds within an already admitted PB opportunity."""
from taiko_bot.recommendation_pilot.actionability import evaluate, target_hash, verified_target

from .contracts import plain
from .inputs import action_id

LIGHT = 'light_pb'
BALANCED = 'balanced_pb'
CHALLENGE = 'challenge_pb'
LABELS = {LIGHT: '轻松', BALANCED: '适当', CHALLENGE: '挑战'}
VARIANTS = frozenset(LABELS)


def scores(current, minimum, stable):
    """Round down to hundreds, leaving room between steps near the admission floor."""
    floor = (minimum + 99) // 100 * 100
    if floor >= stable:
        return stable, stable
    # Even a supported stretch can be unavailable once the sheet reaches its
    # stretch limit. Leave space below the stable cap for both lower tiers.
    gain = stable - current
    easy = max(floor, (current + gain // 2) // 100 * 100)
    middle = (current + gain * 4 // 5) // 100 * 100
    # Allow small gains near the ceiling without inventing a higher score.
    last = (stable - 1) // 100 * 100
    if last > floor:
        middle = min(last, max(floor + 100, middle))
        easy = min(easy, middle - 100)
    else:
        middle = stable
    return easy, middle


def rebind_cohort(details, current, target):
    """Keep the frozen peers, recompute positions for this variant's own threshold."""
    from taiko_bot.recommendation_pilot.cohort_confidence_r19 import cohort_summary

    prior = details.pop('cohort', None)
    if prior and details.get('cohortSource') == 'local-userdata':
        facts = dict(prior, effectiveSampleSize=prior.get('ESS'))
        details['cohort'] = cohort_summary(facts, current, stable=target)


def _checked(row, target, raw, as_of):
    b4 = row['evidence']['b4']
    if not as_of or not verified_target(b4) or not isinstance(raw, dict):
        return None
    original = b4['action']
    estimate = raw.get('estimate')
    if (not isinstance(estimate, dict)
            or original.get('subtype') != 'score_target'
            or b4.get('familyId') != row['family']
            or original.get('canonicalChartId') != row['chart_id']
            or original.get('target_score') != row['target']
            or b4['actionability']['readiness'] != 'ready_now'
            or estimate.get('currentBestScore') != row['currentScore']):
        return None
    scope = dict(original, target_score=target)
    scope['targetHash'] = target_hash(scope)
    verdict = evaluate(scope, raw, as_of=as_of)
    bound = dict(b4, action=scope, actionability=verdict)
    return bound if verdict['readiness'] == 'ready_now' and verified_target(bound) else None


def alternatives(row, evidence, as_of):
    """Use the stable cap itself as the hard target when there is no higher verified one."""
    from .r3_quality_scores import minimum_pb_target, pb_error

    current, stable = row['currentScore'], row['target']
    source = row['evidence']
    details = source['details']
    ceiling = details.get('scoreCeiling')
    minimum = minimum_pb_target(current, ceiling, pb_error(details))
    if minimum is None or type(stable) is not int or not minimum <= stable <= ceiling:
        return
    model = bool(source.get('b4'))
    if model:
        raw = plain(evidence)
        if not raw or not details.get('b4ValidUntil'):
            return
    elif (details.get('localUpper') != stable or not details.get('evidenceValidUntil')
          or details.get('independentFamilies', 0) < 3):
        return
    easy, middle = scores(current, minimum, stable)
    for kind, target in ((LIGHT, easy), (BALANCED, middle)):
        if target == stable:
            continue
        facts = dict(details)
        rebind_cohort(facts, current, target)
        for name in ('challengeB4', 'challengeModel'):
            facts.pop(name, None)
        reason = f"按本谱个人成绩设定{LABELS[kind]}目标，需提升 {target - current:,} 分。"
        check = None
        if model:
            check = _checked(row, target, raw, as_of)
            if not check:
                continue
            facts['classification'] = dict(group='B', reason=reason, readiness='ready_now',
                                           contractRef='B4/Worth-Improving')
        summary = '已单独核验本谱目标分数线' if model else source['summary']
        variant = dict(row, kind=kind, target=target, challenge=None, reason=reason,
                       goal=f'{LABELS[kind]}目标 {target:,} 分', pbBaseId=row['actionId'],
                       lifecycle=dict(field='high_score', threshold=target),
                       evidence=dict(source, details=facts, summary=summary, b4=check))
        variant['actionId'] = action_id(variant)
        yield variant
