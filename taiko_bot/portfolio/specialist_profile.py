"""Rating V1 specialist evidence projected from one authorized Publication."""
from collections import defaultdict
from math import isfinite
from pathlib import Path
from statistics import fmean, median

from taiko_bot.recommendation_pilot.six_dimension import ATTRIBUTES, DIMENSIONS, build_reference, chart_feature, match

from .contracts import plain


LABELS = dict(zip(DIMENSIONS, ('大歌力', '体力', '高速处理', '精度力', '节奏处理', '复合处理')))


def _chart_id(row):
    return f"song:{int(row['song_id'])}:course:{int(row['level'])}"


def _axes(profile_rows, recent):
    """Compare achieved Top20 and available Top20 ceilings *within* each axis.

    Ceilings use Core's six dimensions at perfect accuracy on the same played
    charts. They describe mathematical opportunity, never a predicted outcome.
    Relative gaps below one percentage point are too close to call a weakness.
    """
    axes = {}
    for dim in DIMENSIONS:
        rows = [r for r in profile_rows if r['maximum'][dim] > 0]
        if len(rows) < 20:
            continue
        achieved = sorted(rows, key=lambda r: r['actual'][dim], reverse=True)[:20]
        potentials = sorted((r['maximum'][dim] for r in rows), reverse=True)[:20]
        capacity = fmean(r['actual'][dim] for r in achieved)
        if capacity <= 0:
            continue
        # Ratio is dimensionless and independent of the scale of this axis.
        axes[dim] = dict(capacity=capacity, possible=fmean(potentials),
                         cutoff=achieved[-1]['actual'][dim], coverage=len(rows),
                         top20=[r['id'] for r in achieved],
                         recentImprovedTop20=sum(r['id'] in recent for r in achieved),
                         headroom=max(0.0, 1 - capacity / fmean(potentials)))
    if len(axes) != len(DIMENSIONS):
        return axes, []
    midpoint = median(v['headroom'] for v in axes.values())
    weak = [dim for dim in DIMENSIONS if axes[dim]['headroom'] >= midpoint + 0.01]
    return axes, sorted(weak, key=lambda dim: -axes[dim]['headroom'])[:2]


def prepare(current, rating_path, charts, *, recent_changes=(), legacy_by_dimension=None):
    """Build frozen inputs. Caller supplies pre-bound charts and any dated PB diffs.

    Legacy rows, when supplied, are previously computed original Rating V1
    specialist results on the same snapshot. Otherwise run that exact selector
    on the bounded authorized played pool. No file discovery or TJA extraction.
    """
    from sakura_taiko_core.recommendation import candidates
    from sakura_taiko_core.recommendation.target_score import required_dims_for_target_accuracy
    from taiko_bot.runtime.player.center.recommendation_support import score_calculator as calc

    rating_path = Path(rating_path)
    stats, _, table = calc.build_all_stats_from_records(current['songs'], json_path=rating_path)
    defaults, _ = calc.identity_inputs(rating_path.with_name('song_data.json'))
    reference = build_reference(stats, default_ids=defaults)
    by_chart = {f'song:{s.song_id}:course:{s.level}': s for s in stats if 0 < s.accuracy <= 1}
    recent = {c['canonicalChartId'] for c in recent_changes if (c.get('pbDelta') or 0) > 0}
    raw = {}
    observations = {}
    families = defaultdict(list)
    for chart in charts:
        stat = by_chart.get(chart.chart_id)
        song = plain(chart.evidence.get('feature') or {})
        if not song:
            continue
        raw[chart.chart_id] = song
        if reference is None or (stat is None and (chart.record or chart.current_pb is not None)):
            continue
        try:
            feature = chart_feature(song)
            fit = match(reference, feature, table)
        except (ArithmeticError, TypeError, ValueError):
            continue
        if fit is None:
            continue
        ceiling = required_dims_for_target_accuracy(feature=feature, target_accuracy=1, const_table=table)
        actual = ({dim: getattr(stat, attr) for dim, attr in zip(DIMENSIONS, ATTRIBUTES)}
                  if stat is not None else {})
        if not ceiling or not all(isfinite(v) and v >= 0 for v in (*ceiling.values(), *actual.values())):
            continue
        observations[chart.chart_id] = dict(
            id=chart.chart_id, actual=actual, maximum=ceiling, demand=fit['demand'],
            ratios=fit['ratios'], accuracy=stat.accuracy if stat else None, recentPositive=chart.chart_id in recent)
        # Core groups duplicate song versions per difficulty. The R1.9 family
        # can also unite charts with identical extracted timelines.
        if stat is not None:
            families[chart.family, chart.course].append(observations[chart.chart_id])

    unique = [max(rows, key=lambda row: row['accuracy']) for rows in families.values()]
    axes, weak = _axes(unique, recent)
    legacy = {}
    sources = {}
    keys = {(int(row['id']), int(row['level'])) for row in raw.values()}
    for dim, attr in zip(DIMENSIONS, ATTRIBUTES):
        historical = (legacy_by_dimension or {}).get(dim, (legacy_by_dimension or {}).get(attr))
        if historical is None:
            rows = candidates.recommend_songs(stats, raw, table, attr, 20, default_ids=defaults,
                                              cn_available_chart_keys=keys)
            sources[dim] = 'Rating V1 on eligible played pool'
        else:
            rows = historical
            sources[dim] = 'Frozen Rating V1 Specialist'
        legacy[dim] = [_chart_id(row) for row in rows if row.get('song_id') and row.get('level')]
    return dict(axes=axes, weak=weak, observations=observations, legacy=legacy, legacySource=sources,
                referenceCharts=reference.chart_count if reference else 0,
                referenceAccuracy=reference.accuracy if reference else None,
                recentObservedImprovements=len(recent))
