"""Choose excerpts from the span actually practised, without dating a play by its publication."""
from datetime import datetime
from heapq import nsmallest

from .reward_weeks import SHANGHAI


def _day(at):
    return datetime.fromtimestamp(at, SHANGHAI).date().toordinal()


def _song(chart):
    return chart.partition(':course:')[0]


def shortlist(plays, weight, strongest, start, end):
    """Reserve places in the existing verification budget before large early PBs can fill it.

    Only exact plays locate a day. Retain up to three different songs per day while scanning the
    already deduplicated plays. The subsequent receipt check can widen a claim to an interval.
    """
    if len(weight) <= len(strongest):
        return strongest
    days = {}
    for (_, clock, at), (_, group, _, _, _) in plays.items():
        if clock != 'at' or not start <= at < end:
            continue
        bucket = days.setdefault(_day(at), {})
        song = _song(group[0])
        rank = -weight[group], at, group
        if song not in bucket or rank < bucket[song]:
            bucket[song] = rank
            if len(bucket) > 3:
                del bucket[max(bucket, key=bucket.get)]
    if len(days) < 2:
        return strongest
    first, last = min(days), max(days)
    # Keep the end of the practice span, plus a late breakthrough if the final outing was a repeat.
    late = max((d for d in days if 3 * (last - d) <= last - first and min(days[d].values())[0] < 0),
               default=last)
    picks = [group for d in (first, late, last) for _, _, group in sorted(days[d].values())]
    # A player may practise a single song per outing. Leave room for other songs on nearby dates.
    middle = {}
    for day, bucket in days.items():
        if first < day < last:
            distance = abs(2 * day - first - last)
            for song, (cost, at, group) in bucket.items():
                rank = (cost == 0, 3 * distance > last - first, int(cost), distance, cost, at, group)
                if song not in middle or rank < middle[song]:
                    middle[song] = rank
    picks.extend(row[-1] for row in nsmallest(3, middle.values()))
    return list(dict.fromkeys((*picks, *strongest)))[:len(strongest)]


def _order(item):
    at = item.occurred_at
    return at is None, item.interval_start if at is None else at, item.chart, item.key, item.event_ids


def _unique(items, liked):
    """A saved highlight and a repaired receipt may still refer to the same play or milestone."""
    def rank(item):
        return (item.occurred_at is None, -item.priority, not liked.intersection(item.keys),
                -(item.long_days or 0), -(item.pb_delta or 0), _order(item))

    events, aliases = set(), set()
    for item in sorted(items, key=rank):
        if not events.isdisjoint(item.event_ids) or not aliases.isdisjoint(item.keys):
            continue
        events.update(item.event_ids)
        aliases.update(item.keys)
        yield item


def _excerpts(ranked):
    """One day per page. With only intervals, show a single explicitly qualified example."""
    dated = {item: _day(item.occurred_at) for item in ranked if item.occurred_at is not None}
    if not dated:
        return ranked[:1]
    first, last = min(dated.values()), max(dated.values())
    if first == last:
        return [next(iter(dated))]
    start = min(dated, key=lambda item: item.occurred_at)
    later = [item for item in dated if dated[item] > first and
             (item.kind != 'practice' or item.chart != start.chart)]
    if not later:
        return [start]
    # Use the time between the first and last known outings, even if the year ended quietly.
    # A late improvement beats a plain repeat. Choose the two songs together on the bounded shortlist,
    # so the last outing cannot take the one distinctive song from the middle.
    def late_rank(item):
        return 3 * (last - dated[item]) > last - first, item.kind == 'practice', -dated[item]

    best = min(map(late_rank, later))
    endings = [item for item in later if late_rank(item) == best]
    end = dated[endings[0]]
    pairs = ((mid, late) for mid in later if dated[mid] < end for late in endings
             if mid.kind != 'practice' or _song(mid.chart) not in (_song(start.chart), _song(late.chart)))

    def rank(pair):
        mid, late = pair
        distance = abs(2 * dated[mid] - first - end)
        variety = len({_song(item.chart) for item in (start, mid, late)})
        return (mid.kind == 'practice', 3 * distance > end - first, -mid.priority,
                -variety, distance, -late.priority, -late.occurred_at)

    pair = min(pairs, key=rank, default=None)
    if pair:
        return [start, *pair]
    return [start, min(endings, key=lambda item: (_song(item.chart) == _song(start.chart), -item.priority))]


def select(items, liked, limit, few):
    ranked = list(_unique(items, liked))
    chosen = _excerpts(ranked)[:limit]
    count = len(chosen)
    if few:
        # Preserve sparse independent breakthroughs for later corrections of the anniversary boundary.
        # They remain in the original v1 evidence list without adding pages from the same day.
        charts = {item.chart for item in chosen}
        for item in ranked:
            if len(chosen) >= limit:
                break
            if item.chart not in charts and item.kind != 'practice':
                chosen.append(item)
                charts.add(item.chart)
    return chosen, count
