"""Stream authorized latest snapshots into anonymous chart aggregates.

No disk/network/database access here. The caller supplies a read-only scanner;
account identities and Core results live only in process memory.
"""
from collections import Counter
from math import isfinite

from scripts.recommendation_pilot.snapshot_r17 import _index, _integer


def anonymous_aggregate(value):
    """Strip owner-specific score positions from the reusable Cohort artifact."""
    if isinstance(value, dict):
        return {k:anonymous_aggregate(v) for k,v in value.items()
                if k not in ('currentPosition', 'targetPosition')}
    if isinstance(value, list):
        return [anonymous_aggregate(v) for v in value]
    return value


def player_observation(account_id, payload, *, calculator, config, const_table,
                       default_ids, duplicate_groups):
    from sakura_taiko_core.score.calculation import _compute_results_from_userdata_records
    from sakura_taiko_core.rating.v1 import aggregate_topN_value
    indexed, diagnostics = _index(payload)
    rows = _compute_results_from_userdata_records(list(indexed.values()), config, const_table,
        collapse_duplicate_versions=False, default_ids=default_ids, duplicate_groups=duplicate_groups)
    rating = aggregate_topN_value(rows, 'AI_rating', 20) if rows else None
    # Removing a chart outside Top20 cannot change official Top20. Reuse Core
    # aggregation for affected charts, including the next available result.
    ordered = sorted(rows, key=lambda r: r.AI_rating, reverse=True)
    affected = {f'song:{r.song_id}:course:{r.level}' for r in ordered[:20]}
    excluded = {chart:aggregate_topN_value([r for r in rows
        if f'song:{r.song_id}:course:{r.level}' != chart], 'AI_rating', 20)
        for chart in affected}
    charts = []
    for chart, row in indexed.items():
        crowns = {}
        for source, target in (('clear_cnt', 'clear'), ('full_combo_cnt', 'fullCombo'),
                               ('dondaful_combo_cnt', 'dondafulCombo')):
            value = _integer(row.get(source))
            crowns[target] = None if value is None else value > 0
        charts.append(dict(canonicalChartId=chart, score=_integer(row.get('high_score')), **crowns))
    return dict(accountId=account_id, rating=rating, charts=charts,
                ratingExcludingChart=excluded, ratingExcludingChartDefault=rating,
                ratingChartCount=len(rows)), diagnostics


def coverage_summary(values):
    """Anonymous histogram of chart coverage per account, never account rows."""
    counts = sorted(values)
    if not counts:
        return dict(count=0, minimum=None, median=None, maximum=None, histogram={})
    bins = Counter('0' if n == 0 else '1-19' if n < 20 else '20-99' if n < 100
                   else '100-499' if n < 500 else '500+' for n in counts)
    return dict(count=len(counts), minimum=counts[0], median=counts[len(counts)//2],
                maximum=counts[-1], histogram=dict(bins))


def build_population(selection, *, iter_snapshots, index_class, calculator, config,
                     const_table, default_ids, duplicate_groups, owner_id, progress=None):
    counts = Counter(); chart_counts, rating_counts = [], []
    owner = None

    def players():
        nonlocal owner
        for descriptor, payload in iter_snapshots(selection):
            try:
                item, diag = player_observation(descriptor.account_id, payload,
                    calculator=calculator, config=config, const_table=const_table,
                    default_ids=default_ids, duplicate_groups=duplicate_groups)
            except (ValueError, TypeError, KeyError, ArithmeticError):
                counts['coreCalculationExcluded'] += 1
                if descriptor.account_id == owner_id:
                    raise
                continue
            counts['accountsComputed'] += 1
            counts['ambiguousChartRecordsExcluded'] += len(diag['ambiguousCharts'])
            counts['invalidChartRows'] += diag['invalidRows']
            counts['ratingUnavailableAccounts'] += int(item['rating'] is None or not isfinite(item['rating']))
            positive = sum(type(c['score']) is int and c['score'] > 0 for c in item['charts'])
            chart_counts.append(positive); rating_counts.append(item['ratingChartCount'])
            if descriptor.account_id == owner_id:
                owner = item
            if progress and counts['accountsComputed'] % 200 == 0:
                progress(dict(stage='local-current-accounts', count=counts['accountsComputed']))
            yield item

    index = index_class(players())
    if owner is None:
        raise ValueError('Authorized owner missing from verified current snapshots')
    return index, owner, dict(**counts, positiveChartsPerAccount=coverage_summary(chart_counts),
                             ratingChartsPerAccount=coverage_summary(rating_counts))
