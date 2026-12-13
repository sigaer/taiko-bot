"""Chart-bound R3 score targets. Local comparisons never provide B4 readiness."""
from collections import defaultdict
from datetime import datetime, timedelta
from functools import lru_cache
from math import ceil, isfinite

from sakura_taiko_core.chart.scoreline_dataset import build_chart_index
from sakura_taiko_core.recommendation import center

from taiko_bot.recommendation_pilot.review_adapter_r12 import digest
from taiko_bot.recommendation_pilot.scoring_r18 import score_ceiling
from . import flag
from .contracts import EvidenceBundle, RecommendationAction, RecommendationLifecycle
from .inputs import read, stamp
from .outcomes import source_time

REFERENCE = 760_000
RANK_KEYS = ('baicui', 'tongcui', 'yincui', 'jinya', 'fenya', 'ziya', 'goku')
BADGES = ('无档', '白粹', '铜粹', '银粹', '金雅', '粉雅', '紫雅', '极')


@lru_cache(maxsize=2)
def _metadata(path, identity):
    return build_chart_index(read(path))[0]


def metadata(songs):
    path = songs / 'taiko_goku_onis.json'
    return _metadata(path, stamp(path))


def bound_metadata(chart, structure, catalog):
    key = (int(chart.chart_id.split(':')[1]), chart.course)
    row = catalog.get(key)
    if (not row or center._is_double_chart(row) or row.get('is_offline')
            or not structure.get('sourceHash') or structure.get('id') != chart.chart_id
            or type(row.get('max_combo')) is not int or row['max_combo'] <= 0
            or row['max_combo'] != structure.get('notes')):
        return None
    return row


def next_badge(record, row, source):
    rank = flag._int(record.get('best_score_rank'))
    if rank not in range(1, 8) or (rank == 1 and source != 'wahlap'):
        return None
    lines = row.get('rating_scores') or {}
    thresholds = [lines.get(key) for key in RANK_KEYS]
    if (any(type(n) is not int or n <= 0 for n in thresholds)
            or thresholds != sorted(set(thresholds))):
        return None
    return rank + 1, RANK_KEYS[rank - 1], thresholds[rank - 1]


def minimum_pb_target(pb, ceiling, error):
    if (type(pb) is not int or type(ceiling) is not int or not 0 < pb < ceiling
            or type(error) not in (float, int) or not isfinite(error) or error < 0):
        return None
    minimum = max(1000, min(5000, 100 * ceil(.1 * error * ceiling / 100)))
    return max(REFERENCE, pb + minimum)


def valuable(pb, target, ceiling, error):
    minimum = minimum_pb_target(pb, ceiling, error)
    return minimum is not None and type(target) is int and minimum <= target <= ceiling


def pb_error(details):
    if 'localUpper' in details:
        return details.get('localIQR')
    models = details.get('models') or {}
    selected = models.get(details.get('stableSource'), {})
    error = selected.get('residual')
    if error is None:
        errors = [m['residual'] for m in models.values() if type(m.get('residual')) in (float, int)]
        error = max(errors, default=None)
    return error


def valid_pb(action, chart, ceiling):
    details = action.evidence.details
    error = pb_error(details)
    # A retained review may have passed B4 on a different stable/challenge proposal.
    # Recheck each numeric slot against its current independent model decision.
    decisions = chart.evidence.get('decision', {}).get('targets', {})
    upper = decisions.get('stable', {}).get('executableTarget')
    challenge_upper = decisions.get('pb_challenge', {}).get('executableTarget')
    return (type(upper) is int and action.target <= upper
            and (action.challenge is None or type(challenge_upper) is int and action.challenge <= challenge_upper)
            and details.get('scoreCeiling') == ceiling
            and valuable(chart.current_pb, action.target, ceiling, error)
            and (action.challenge is None or action.target < action.challenge <= ceiling))


def single_route(raw, structure):
    """Some score tables omit route metadata. A bound, successful TJA extraction can establish it."""
    if 'branching' in raw:
        return raw['branching'] is False
    timing = structure.get('timing') or {}
    return bool(not structure.get('error') and not structure.get('routes')
                and structure.get('noteSignature') and structure.get('sourceHash')
                and timing.get('sourceHash') == structure['sourceHash']
                and timing.get('notes') == structure.get('notes') == raw['max_combo'])


def local_entry(chart, raw, structure, as_of):
    if not raw or not chart.current_pb:
        return None, 'missing_score_or_metadata'
    if structure.get('error') or not single_route(raw, structure):
        return None, 'unverified_single_route_or_structure'
    timing = structure.get('timing') or {}
    peak = (timing.get('whole') or {}).get('peak4sHz')
    if (timing.get('sourceHash') != structure['sourceHash']
            or type(peak) not in (float, int) or peak <= 0):
        return None, 'missing_bound_peak_density'
    cutoff = source_time(chart.record.get('update_datetime'))
    if not cutoff or not as_of - timedelta(days=90) <= cutoff <= as_of:
        return None, 'outside_personal_time_window'
    ceiling = score_ceiling(raw)
    if type(ceiling) is not int or not 0 < chart.current_pb <= ceiling:
        return None, 'invalid_score_or_ceiling'
    return (chart, ceiling, raw['max_combo'], peak, cutoff), None


def local_rows(charts, sources, structures, as_of):
    """One entry per direct PB with a current, unambiguous chart and practice time."""
    groups = defaultdict(list)
    for chart in charts:
        cid = chart.chart_id
        entry, _ = local_entry(chart, sources.get(cid), structures[cid], as_of)
        if entry:
            groups[chart.course, chart.stars].append(entry)
    return groups


def nearby(entry, peers):
    chart, _, notes, peak, _ = entry
    for other, limit, length, load, when in peers:
        if (other.family == chart.family or not .8 <= length / notes <= 1.25
                or not .85 <= load / peak <= 1.18):
            continue
        # One star harder is useful evidence only when measured length and peak rate
        # both meet the target chart. Easier courses remain separate.
        if other.stars > chart.stars and (length < notes or load < peak):
            continue
        yield other, limit, when


def local_support(entry, peers):
    chart, ceiling, _, _, cutoff = entry
    families = {}
    for other, limit, when in nearby(entry, peers):
        fraction = other.current_pb / limit
        previous = families.get(other.family)
        if previous is None or fraction < previous[0]:
            families[other.family] = fraction, when
    if len(families) < 3:
        return None
    ratios = sorted(value[0] for value in families.values())
    q25 = ratios[(len(ratios) - 1) // 4]
    spread = ratios[3 * (len(ratios) - 1) // 4] - q25
    if spread > .08:
        return None
    # Limit transfer from other families. Never raise the proposal to a product floor.
    upper = min(chart.current_pb + .02 * ceiling, (chart.current_pb + q25 * ceiling) / 2)
    return dict(localUpper=int(upper // 100) * 100, independentFamilies=len(families),
                localIQR=spread, scoreCeiling=ceiling, referenceRollIPS=20,
                evidenceValidUntil=(min(cutoff, *(v[1] for v in families.values())) + timedelta(days=90)).isoformat())


def local_badge_support(entry, peers, step):
    if not step:
        return None
    chart, ceiling, _, _, played = entry
    rank, _, threshold = step
    if not 0 < threshold - chart.current_pb <= .02 * ceiling:
        return None
    observed = {}
    for other, limit, when in nearby(entry, peers):
        badge = flag._int(other.record.get('best_score_rank'))
        # Every comparable family is in the denominator, including unknown badge state.
        # To transfer this target, each supporting family needs both the actual
        # badge and a demonstrated normalized score covering this exact line.
        qualifies = (badge in range(rank, 9) and other.current_pb / limit >= threshold / ceiling)
        prior, cutoff = observed.get(other.family, (True, when))
        observed[other.family] = prior and qualifies, min(cutoff, when)
    supporting = [at for result, at in observed.values() if result]
    if len(supporting) < 3 or 3 * len(supporting) < 2 * len(observed):
        return None
    return dict(badgeSupported=True, demonstratedRank=rank, demonstratedThreshold=threshold,
                supportingFamilies=len(supporting), comparedFamilies=len(observed),
                evidenceValidUntil=(min(played, *supporting) + timedelta(days=90)).isoformat())


def local_pb(chart, support, strict):
    before = chart.current_pb
    target = support['localUpper']
    if (target <= before or strict and
            not valuable(before, target, support['scoreCeiling'], support['localIQR'])):
        return None
    return RecommendationAction('pb', chart.chart_id, 'stable_pb', f'当前 PB {before:,}',
        f'稳定达到 {target:,} 分', f'同课程相近谱面的个人成绩支持在本谱尝试提升 {target-before:,} 分。',
        EvidenceBundle('有限', '依据本谱成绩与同课程相近谱面的个人实绩',
                       dict(support, stableSource='同课程局部实绩')),
        RecommendationLifecycle('high_score', target), target=target)


def badge_action(chart, raw, step, support, strict, as_of):
    rank, key, target = step
    before = chart.current_pb
    ceiling = score_ceiling(raw)
    if (type(ceiling) is not int or not before or not before < target <= ceiling
            or strict and target < REFERENCE):
        return None
    authority = digest(raw)
    b4 = flag._b4(chart, rank, target, authority, as_of)
    if b4:
        cutoff = datetime.fromisoformat(chart.evidence['prediction']['V1']['evidence']['prediction']['featureCutoff'])
        extra = dict(b4ValidUntil=(cutoff + timedelta(days=30)).isoformat())
        confidence = '高' if b4['actionability']['readiness'] == 'ready_now' else '中'
        summary = '已用个人预测单独核验下一档分数线'
    elif support and (target <= support.get('localUpper', 0)
                      or support.get('demonstratedThreshold') == target and support.get('demonstratedRank') == rank):
        confidence, extra = '有限', support
        summary = '本谱及同课程相近谱面的实绩支持尝试下一档'
    else:
        return None
    return RecommendationAction('flag', chart.chart_id, 'flag_' + key,
        f'{BADGES[rank-2]}，当前 {before} 分', f'取得{BADGES[rank-1]}',
        f'距下一档{BADGES[rank-1]}差 {target-before} 分', EvidenceBundle(confidence, summary,
            dict(extra, observedRank=rank-1, targetRank=rank, scoreline=target,
                 scorelineHash=authority, rollSpeedIPS=20), b4 or {}),
        RecommendationLifecycle('best_score_rank', rank), target=target)
