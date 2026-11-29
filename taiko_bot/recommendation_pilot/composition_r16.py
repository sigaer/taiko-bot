"""Compose ranked R1.6 candidates without changing their evidence or B4 status.

Quality tiers are supplied by the model. Diversity only breaks ordering inside
one tier; it cannot restore a rejected action or promote a lower-quality tier.
There is no target-count quota and no combined numerical recommendation score.
"""
from collections import Counter
from copy import deepcopy
from math import isfinite

from .cohort_models_r14 import canonical

VERSION = 'bot-r1.6-composition/1'
AXES = ('course', 'star', 'targetDimension')


def _mapping(value):
    return value if isinstance(value, dict) else {}


def _label(value):
    if not isinstance(value, str) or not value.strip():
        return None
    label = value.strip()
    return None if label.lower() in ('unknown', 'unavailable', 'none') else label


def _features(row, metadata):
    """Use explicit metadata only; neither BPM nor skill scores infer a type."""
    meta = _mapping(metadata)
    family = meta.get('familyId', row.get('familyId'))
    family = str(family) if type(family) in (str, int) and str(family).strip() else None
    family = ('explicit', family) if family is not None else ('song', str(row['song_id']))
    star = next((value for value in (meta.get('star'), meta.get('stars'),
                row.get('star'), row.get('stars'))
                if type(value) in (int, float) and isfinite(value) and 1 <= value <= 10), None)
    adaptive = _mapping(_mapping(row.get('adaptive')).get('training'))
    action = _mapping(row.get('action'))
    dimension = next((label for value in (meta.get('targetDimension'),
                      row.get('targetDimension'), row.get('weak_dimension'),
                      action.get('targetDimension'), adaptive.get('targetDimension'))
                      if (label := _label(value)) is not None), None)
    return family, dict(course=row['level'], star=star, targetDimension=dimension)


def compose_candidates(rows, *, limit=20, metadata_by_chart=None):
    """Select from the entire ranked pool, preserving independent quality gates.

    Within each tier, prefer less represented courses, then stars, then target
    dimensions, with input rank resolving ties. Unknown values have the current
    largest occupancy on that axis: they create no artificial novelty bucket.
    Explicit family IDs are authoritative; otherwise only the same song's
    courses form a family. No aliases are guessed from titles.

    This is display composition, not Priority classification. Callers continue
    to apply the existing B4 compose_priority function to the selected actions.
    """
    if type(limit) is not int or not 0 <= limit <= 20:
        raise ValueError('Display limit must be between 0 and 20')
    metadata_by_chart = metadata_by_chart or {}
    source = list(rows)
    entries, skipped = [], []
    for index, row in enumerate(source):
        chart = canonical(row)
        quality = _mapping(row.get('qualityR16'))
        tier = quality.get('tier')
        reason = ('INVALID_CHART_ID' if chart is None else
                  'QUALITY_INELIGIBLE' if quality.get('eligible') is not True else
                  'QUALITY_TIER_UNKNOWN' if type(tier) is not int or tier < 0 else None)
        if reason:
            skipped.append(dict(canonicalChartId=chart, originalRank=index + 1, reason=reason))
            continue
        family, features = _features(row, metadata_by_chart.get(chart))
        entries.append(dict(row=row, chart=chart, index=index, tier=tier,
                            family=family, features=features))
    entries.sort(key=lambda item: (item['tier'], item['index']))
    seen_charts, unique = set(), []
    for entry in entries:
        if entry['chart'] in seen_charts:
            skipped.append(dict(canonicalChartId=entry['chart'], originalRank=entry['index'] + 1,
                                reason='DUPLICATE_CHART'))
        else:
            unique.append(entry)
            seen_charts.add(entry['chart'])
    selected, families = [], set()
    counts = {axis: Counter() for axis in AXES}
    for tier in sorted({item['tier'] for item in unique}):
        pending = [item for item in unique if item['tier'] == tier]
        while pending:
            remaining = []
            for entry in pending:
                if entry['family'] in families:
                    skipped.append(dict(canonicalChartId=entry['chart'], originalRank=entry['index'] + 1,
                                        reason='FAMILY_ALREADY_SELECTED'))
                else:
                    remaining.append(entry)
            pending = remaining
            if not pending:
                break
            if len(selected) >= limit:
                skipped.extend(dict(canonicalChartId=item['chart'], originalRank=item['index'] + 1,
                                    reason='DISPLAY_LIMIT') for item in pending)
                break

            def novelty(entry):
                return tuple(counts[axis][entry['features'][axis]]
                             if entry['features'][axis] is not None else
                             max(counts[axis].values(), default=0)
                             for axis in AXES) + (entry['index'],)

            chosen = min(pending, key=novelty)
            pending.remove(chosen)
            selected.append(chosen)
            families.add(chosen['family'])
            for axis in AXES:
                if chosen['features'][axis] is not None:
                    counts[axis][chosen['features'][axis]] += 1
    selections = [dict(canonicalChartId=item['chart'], originalRank=item['index'] + 1,
                       selectedRank=index + 1, tier=item['tier'])
                  for index, item in enumerate(selected)]
    coverage = {axis: [dict(value=value, count=count) for value, count in counts[axis].items()]
                for axis in AXES}
    return dict(rows=deepcopy([entry['row'] for entry in selected]), audit=dict(
        version=VERSION, inputCount=len(source), eligibleCount=len(entries),
        uniqueEligibleCount=len(unique), selectedCount=len(selected), limit=limit,
        selections=selections, selectedCharts=[entry['chart'] for entry in selected],
        rankChanged=sum(item['originalRank'] != item['selectedRank'] for item in selections),
        skipped=sorted(skipped, key=lambda item: item['originalRank']), coverage=coverage,
        unknownCoverage={axis: sum(item['features'][axis] is None for item in selected)
                         for axis in AXES},
        policy='quality-tier/course-occupancy/star-occupancy/dimension-occupancy/input-rank',
        actionabilityChanged=False))
