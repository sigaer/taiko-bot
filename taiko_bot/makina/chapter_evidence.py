"""One window of verified practice, reduced to a small summary that can be kept. No identities, no raw observations."""
from collections import Counter, defaultdict
from dataclasses import asdict, fields
from datetime import datetime
from heapq import nsmallest
import json

from . import anniversary_moments, chapter_windows, evidence, first_delivery, goal_rewards, practice_changes, practice_revision
from .display_projection import DIRECTIONS
from .reward_weeks import SHANGHAI
from .shared_experience import Experience, _experience, _groups
from .shared_experience_evidence import crown_change, long_days, verify
from .shared_experience_query import _FACTS, _initial_passes, _published

DAY = 86400
# How many (chart, score version) pairs are rechecked in full to find the moments of one window.
CANDIDATES = 12
# A live timeline's unresolved flag can change between reads. It is not an archived letter fact.
_FIELDS = tuple(field.name for field in fields(Experience) if field.name != 'pending_history')
_CROWN_WEIGHT = dict(clear=3, full_combo=6, dondaful_combo=7)

def play_key(chart, occurred_at, detail):
    """One play, however often it was recorded.

    While a goal on the chart stays open, each later sync proves the same play again from the goal's
    baseline. The source clock names it, or the play counter where only an interval is known.
    """
    if occurred_at is not None:
        return chart, 'at', occurred_at
    count = json.loads(detail)['current_observation']['record']['stage_cnt']
    if type(count) is not int or count <= 0:
        raise ValueError('missing or invalid play count')
    return chart, 'count', count


def _span(kind, at, low, high, detail):
    """The clock of a fact, never narrower than its proof."""
    if at is not None and kind == 'goal' and detail.get('delta') != 1:
        at = None  # the last play of several dates neither the first success nor its week
    if at is not None:
        return at, at
    return (low, high) if low is not None and high is not None and low <= high else None


def specialty(raw):
    """The training direction of a play that answered a specialist goal."""
    try:
        spec = json.loads(raw)
        return DIRECTIONS.get((spec.get('action') or {}).get('kind')) if (
            spec.get('behavior_category') == 'specialist') else None
    except (TypeError, ValueError, AttributeError):
        return None


def session_pass(row, spec, start, end):
    """A specialist pass needs attendance alone. This dates neither the first attempt nor its grade."""
    at = row['occurred_at']
    return (row['kind'] == 'goal' and at is not None and start <= at < end
            and spec.get('behavior_category', spec['category']) == 'specialist' and goal_rewards.counts(spec))


def month_of(stamp):
    day = datetime.fromtimestamp(stamp, SHANGHAI)
    return day.year * 12 + day.month - 1


def _gap(spans, days, start, end):
    """The longest stretch between two records that no known interval reaches into."""
    best, reach = None, None
    for low, high in sorted(spans):
        # A week overlapping the letter can also include plays from the adjacent year.
        if (reach is not None and start <= reach and low < end and low - reach >= days * DAY
                and (best is None or low - reach > best[1] - best[0])):
            best = reach, low
        reach = high if reach is None else max(reach, high)
    return list(best) if best else None


def _breakthroughs(scores, limit):
    """First and last verified best of one chart, only where both ends are the same source and chart."""
    result = []
    for chart, rows in scores.items():
        rows.sort(key=lambda row: row[1]['sequence'])
        last = rows[-1][2]
        rows = [row for row in rows if evidence._same_player(row[1], last) and evidence._same_player(row[2], last)]
        if not rows:
            continue
        before, after = evidence.score_floor(rows[0][1]), rows[-1][2]['record']['high_score']
        if type(before) is int and type(after) is int and 0 < before < after:
            result.append(dict(chart=chart, before=before, after=after, first=list(rows[0][3]), last=list(rows[-1][3]),
                               events=sorted({rows[0][0], rows[-1][0]})))
    return sorted(result, key=lambda row: (row['before'] - row['after'], row['chart']))[:limit]


def _favourites(conn, player, start, end):
    """Memories the player chose to keep come first."""
    return {row[0] for row in conn.execute(
        'SELECT memory_key FROM personal_memory WHERE player=? AND sort_at>=? AND sort_at<? '
        'AND favorite_at IS NOT NULL ORDER BY sort_at DESC,number DESC LIMIT 24', (player, start, end))}


def in_period(fact, start, end):
    """A dated play does not date a PB or crown from a multi-play publication."""
    if fact.occurred_at is not None:
        return start <= fact.occurred_at < end
    return (fact.interval_start is not None and fact.interval_end is not None
            and start <= fact.interval_start <= fact.interval_end < end)


def _highlight_sources(rows, stages):
    """Leave an isolated repeat out of a letter's search for breakthroughs.

    The caller has already counted every play. A repeat with no sibling
    contributes only a practice key, which can join another group only at
    the same chart and stage count. Keep both axes of any possible join.
    """
    if stages is None or any(type(stages.get(r['id'])) is not int for r in rows):
        # A clipped sibling, a late correction, or a counterless source.
        return rows
    publications = Counter((r['chart'], r['publication']) for r in rows)
    counts = Counter((r['chart'], stages[r['id']]) for r in rows)
    return [r for r in rows if r['kind'] != 'play' or stages[r['id']] <= 1
            or publications[r['chart'], r['publication']] > 1
            or counts[r['chart'], stages[r['id']]] > 1]


def period_experiences(conn, grant, now, groups, start, end, *, highlight_stages=None):
    """Verify the selected (chart, publication) groups and clip each fact before combining it."""
    if not groups:
        return []
    player = grant.player_id
    grant.verify(player)
    # Resolve each publication once, before receipt joins. With stale
    # statistics a correlated IN (UNION ALL ...) can repeat every probe
    # for every historical fact on an account.
    rows = _published(conn, player, groups)
    if highlight_stages is not None:
        rows = _highlight_sources(rows, highlight_stages)
    passes = _initial_passes(conn, rows, grant, now)
    found = defaultdict(dict)
    for row in rows:
        fact = verify(row, conn=conn, grant=grant, now=now, initial=passes.get(row['initial_id']))
        # Clip before grouping so an in-period headline cannot carry an undated secondary fact.
        if fact and in_period(fact, start, end):
            found[row['chart'], row['publication']][fact.id] = fact
    batches = {max(facts): tuple(facts.values()) for facts in found.values()}
    items = (_experience(cursor, keys, facts, now) for cursor, keys, facts in _groups(batches))
    return [item for item in items if item]


def _when(item):
    return item.occurred_at or item.interval_end or item.observed_at


def pack(item):
    # Whether today is an anniversary of the moment is a property of the reader's day, not of the record.
    row = asdict(item)
    row['labels'] = sorted(item.labels - {'历史上的今天'})
    return {key: row[key] for key in _FIELDS}


def unpack(row):
    """A kept moment, or None when it was written by an incompatible version."""
    try:
        row = {name: row[name] for name in _FIELDS if name in row}
        return Experience(**dict(row, labels=frozenset(row['labels']), keys=tuple(row['keys']),
                                 event_ids=tuple(row['event_ids']), support_ids=tuple(row.get('support_ids', ()))))
    except (KeyError, TypeError):
        return None


def _moments(items, liked, limit, few):
    ranked = sorted(items, key=lambda item: (not liked.intersection(item.keys), -item.priority, -(item.long_days or 0),
                                             -(item.pb_delta or 0), _when(item), item.key))
    chosen, charts = [], set()
    for item in ranked:
        # A plain play is an entry in the counts. It is a moment only where little else was recorded.
        if item.chart in charts or (item.kind == 'practice' and chosen and not few):
            continue
        charts.add(item.chart)
        chosen.append(item)
        if len(chosen) == limit:
            break
    return sorted(chosen, key=lambda item: (_when(item), item.key))


def _archived(kept, start, end):
    """The account's previously verified highlights can outlive their issuing binding."""
    items = {}
    for body in kept:
        for row in (*body.get('moments', ()), body.get('first')):
            item = unpack(row) if row else None
            if item and item.event_ids and in_period(item, start, end):
                items[item.event_ids] = item
    return items.values()


def summarize(conn, grant, start, end, now, *, moments=3, breakthroughs=1, gap_days=28,
              introduction=False, kept=(), rows=None, annual=False):
    """Every number is a count of this player's rows inside [start, end). Straddling facts are left out."""
    player = grant.player_id
    weeks, months = defaultdict(lambda: [0, set()]), Counter()
    charts, directions = defaultdict(lambda: [0, set(), None]), defaultdict(lambda: [0, set()])
    goals, golds, crowns = set(), set(), set()
    scores, weight, spans = defaultdict(list), Counter(), []
    records = loose = 0
    earliest = None
    plays, bests = {}, {}
    # Reuse the current window to check *every* component of a saved moment.
    # A superseded PB, crown or goal drops out even if the play survives.
    saved = _archived(kept, start, end)
    needed = {key: item.chart for item in saved for key in item.event_ids}
    valid = {}
    if rows is None:
        rows = chapter_windows.read(conn, player, start, end)
    for row in rows:
        try:
            number, chart, kind, target, publication, at, lower, upper, week, raw, started, proof, _ = row
            group = chart, publication
            if needed and needed.get(number) == chart:
                prior = json.loads(proof) if proof and kind in ('goal', 'gold') else {}
                zone = _span(kind, at, lower, upper, prior)
                if clock := prior.get('gold_clock'):
                    zone = _span('gold', clock['occurred_at'], clock['interval_start'], clock['interval_end'], {})
                if zone and start <= zone[0] and zone[1] < end:
                    valid[number] = group
            if kind == 'play':
                key = play_key(chart, at, proof)
                span = _span(kind, at, lower, upper, {})
                known = plays.get(key)
                if span and (known is None or span[1] - span[0] < known[0][1] - known[0][0]):
                    plays[key] = span, group, week, raw, number
                continue
            detail = json.loads(proof) if proof else {}
            span = _span(kind, at, lower, upper, detail)
            if span is None or not (start <= span[0] and span[1] < end):
                if kind == 'goal' and session_pass(row, json.loads(raw), start, end):
                    goals.add(target)
                continue
            if kind == 'growth-pb':
                previous, current = detail['previous_observation'], detail['current_observation']
                before, after = evidence.score_floor(previous), current['record']['high_score']
                known = bests.get((chart, after))
                # The narrowest pair of observations is the step itself; wider ones repeat it from the goal's start.
                if known is None or previous['sequence'] > known[1]['sequence']:
                    bests[chart, after] = number, previous, current, span, group, after - before
                continue
            spec = json.loads(raw)
            if kind in ('goal', 'gold') and goal_rewards.counts(spec):
                weight[group] = max(weight[group], 2)
                if kind == 'goal':
                    goals.add(target)
                    days = long_days(started, None if span[0] != span[1] else span[0], *span)
                    if days:
                        weight[group] = max(weight[group], 5 + min(days, 365) / 1000)
                if kind == 'gold' or goal_rewards.confirmed(spec, detail, period=(start, end)):
                    golds.add(target)
                    weight[group] = max(weight[group], 4)
            crown = crown_change(kind, spec, detail)
            if crown and (chart, crown) not in crowns:
                crowns.add((chart, crown))
                weight[group] = max(weight[group], _CROWN_WEIGHT[crown])
        except (KeyError, TypeError, ValueError, AttributeError):
            continue  # one unreadable old row must not hide the rest of the chapter
    for (chart, _), (number, previous, current, span, group, gain) in bests.items():
        scores[chart].append((number, previous, current, span))
        weight[group] = max(weight[group], 4 + min(gain, 999999) / 1e6)
    # A single contract can cover many plays. Decode it once per window.
    labels = {}
    for span, group, week, raw, number in plays.values():
        spans.append(span)
        if not (start <= span[0] and span[1] < end):
            continue
        records += 1
        weight[group] += 0
        chart = group[0]
        known = charts[chart]
        known[0] += 1
        known[2] = min(known[2] or span, span)
        if week is None:
            loose += 1
        else:
            weeks[week][0] += 1
            weeks[week][1].add(chart)
            known[1].add(week)
        month = month_of(span[0])
        if span[0] == span[1] or month == month_of(span[1]):
            months[month] += 1
        if raw not in labels:
            labels[raw] = specialty(raw)
        label = labels[raw]
        if label:
            directions[label][0] += 1
            if week is not None:
                directions[label][1].add(week)
        if earliest is None or (span[1], number) < earliest[0]:
            earliest = (span[1], number), group
    # The number of full rechecks is constant, however much was practised.
    liked = _favourites(conn, player, start, end)
    top = nsmallest(CANDIDATES, weight, key=lambda group: (-weight[group], group))
    if annual:
        top = anniversary_moments.shortlist(plays, weight, top, start, end)
    if earliest:
        # The earliest end of two overlapping intervals cannot tell us which song was played first.
        (high, event), _ = earliest
        if any(span[0] < high and number != event for span, _, _, _, number in plays.values()
               if start <= span[0] and span[1] < end):
            earliest = None
    if earliest and earliest[1] not in top:
        top.append(earliest[1])
    if liked:
        top += _liked_groups(conn, player, liked, weight, top)
    items = period_experiences(conn, grant, now, top, start, end)
    if valid:
        # A newly arrived record can shift the middle of a year. A previously shown song outside
        # today's shortlist must not win just because this is a correction rather than a first build.
        eligible = {key for key, group in valid.items() if not annual or group in top}
        fresh = {key for item in items for key in item.event_ids}
        items.extend(item for item in saved if eligible.issuperset(item.event_ids) and fresh.isdisjoint(item.event_ids))
    # A later play on the same chart cannot stand in for an unverified first play.
    first = next((item for item in items if earliest and earliest[0][1] in item.event_ids), None)
    steps = _breakthroughs(scores, breakthroughs)
    favourite = max(charts.items(), key=lambda pair: (len(pair[1][1]), pair[1][0], pair[0]), default=None)
    if favourite:
        chart, (count, known_weeks, span) = favourite
        favourite = dict(chart=chart, records=count, weeks=len(known_weeks), first=list(span)) if (
            len(known_weeks) > 1 or count > 2) else None
    if annual:
        chosen, count = anniversary_moments.select(items, liked, moments, records <= moments)
    else:
        chosen = _moments(items, liked, moments, records <= moments)
    summary = dict(
        records=records, charts=len(charts), loose=loose,
        weeks=[[week, count, len(seen)] for week, (count, seen) in sorted(weeks.items())],
        months=[[month, count] for month, count in sorted(months.items())],
        goals=len(goals), golds=len(golds),
        crowns=[[kind, sum(found == kind for _, found in crowns)] for kind in _CROWN_WEIGHT
                if any(found == kind for _, found in crowns)],
        bests=len(scores), breakthroughs=steps, favorite=favourite,
        directions=[[label, len(seen), count] for label, (count, seen) in
                    sorted(directions.items(), key=lambda pair: (-len(pair[1][1]), -pair[1][0], pair[0]))],
        first=pack(first) if first else None, moments=[pack(item) for item in chosen],
        gap=_gap(spans, gap_days, start, end))
    if annual:
        summary['excerpt_count'] = count
    if introduction:
        sheet = first_sheet(conn, player, reached=goals)
        summary['sheet'] = sheet if sheet and start <= sheet['at'] < end else None
    return summary


def _liked_groups(conn, player, liked, weight, top):
    """Kept goals carry their target id, so they can be found again without a scan."""
    targets = {int(key.partition('/')[2]) for key in liked
               if key.startswith(('goal/', 'gold/')) and key.partition('/')[2].isdigit()}
    if not targets:
        return []
    rows = conn.execute("SELECT chart,publication FROM practice_event WHERE player=? AND kind IN ('goal','gold') "
                        'AND target_id IN (' + ','.join('?' for _ in targets) + ')', (player, *sorted(targets)))
    return sorted({tuple(row) for row in rows if tuple(row) in weight and tuple(row) not in top})


def first_sheet(conn, player, *, reached=None):
    """Use the delivery id, not the second it arrived. A letter counts only goals proved within its year."""
    rows = first_delivery.sheet(conn, player)
    goals = [row for row in rows if goal_rewards.counts(json.loads(row['spec']))]
    if not goals:
        return None
    count = sum(row['status'] == 'completed' if reached is None else row['id'] in reached for row in goals)
    return dict(at=goals[0]['at'], goals=len(goals), reached=count)


def _first_plays(conn, grant, ids):
    for offset in range(0, len(ids), 250):
        batch = ids[offset:offset+250]
        query = _FACTS + "e.kind='play' AND e.id IN (" + ','.join('?' for _ in batch) + ')'
        for row in conn.execute(query, (grant.player_id, *batch)):
            fact = verify(row, conn=conn, grant=grant)
            if not fact:
                try:
                    if json.loads(row['detail'])['current_observation']['binding'] == grant.binding_observation:
                        continue
                except (ValueError, TypeError, KeyError):
                    continue
            yield row['chart'], fact


def _after_rebinding(conn, grant, charts):
    """An earlier binding can own the chart's first event. Never borrow that observation for a comparison."""
    anchor = practice_changes.cursor(conn, grant) if charts else None
    if not anchor:
        return
    enrolled = json.loads(anchor)['enrolled']
    for offset in range(0, len(charts), 250):
        batch = charts[offset:offset+250]
        query = ("SELECT MIN(id) FROM practice_event e WHERE player=? AND kind='play' AND observed_at>=? "
                 "AND chart IN (" + ','.join('?' for _ in batch) + ") "
                 "AND json_extract(detail,'$.current_observation.binding')=? AND " + practice_revision.current() +
                 " GROUP BY chart")
        ids = [row[0] for row in conn.execute(query, (grant.player_id, enrolled, *batch, grant.binding_observation))]
        yield from _first_plays(conn, grant, ids)


def _starts(conn, grant):
    """Earliest usable observation on this binding, including self-chosen charts."""
    player = grant.player_id
    starts = {}

    def add(chart, started, then):
        if (chart not in grant.eligible or chart in grant.ambiguous_charts
                or then.get('binding') != grant.binding_observation or then.get('source') != grant.source
                or not evidence._complete_counters(then) or then['record']['stage_cnt'] < 1):
            return
        if chart not in starts or then['sequence'] < starts[chart][1]['sequence']:
            starts[chart] = (started, then)

    for chart, started, raw in conn.execute(
            'SELECT chart,started_at,baseline FROM practice_observation WHERE player=?', (player,)):
        try:
            add(chart, started, json.loads(raw))
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
    pointers = [item['first'] for raw, in conn.execute(
        "SELECT value FROM makina_progress WHERE player=? AND kind='chart'", (player,))
                if 'first' in (item := json.loads(raw))]

    def personal(fact):
        then = fact.previous
        if not (then['record'].get('stage_cnt') and then['record'].get('high_score')):
            # A debut establishes a real first score. Never compare to a fabricated zero.
            then = fact.current
        synced = int(evidence.source_time(then['syncedAt']).timestamp())
        add(fact.chart, synced, then)

    missing = set()
    for chart, fact in _first_plays(conn, grant, pointers):
        if fact:
            personal(fact)
        elif chart in grant.eligible and chart not in grant.ambiguous_charts:
            missing.add(chart)
    for _, fact in _after_rebinding(conn, grant, sorted(missing)):
        if fact:
            personal(fact)
    return starts


def standings(conn, grant, starts=None):
    """One pair per chart. Read current scores once, even for a full page of personal practice."""
    starts = _starts(conn, grant) if starts is None else starts
    live = evidence.capture_many(grant, starts) if starts else {}
    found = []
    for chart, (started, then) in starts.items():
        try:
            change = _change(then, live[chart])
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
        if change:
            found.append((change, chart, started, then))
    found.sort(key=lambda row: (-row[0]['stage'], -row[0]['gain'], row[1]))
    return found


def _change(then, now):
    if not (evidence._complete_counters(then) and evidence._complete_counters(now) and evidence._same_player(then, now)
            and then['sequence'] < now['sequence']):
        return None
    old, new = then['record'], now['record']
    if (old['stage_cnt'] < 1 or old['high_score'] < 1
            or new['stage_cnt'] < old['stage_cnt'] or new['high_score'] < old['high_score']
            or new['best_score_rank'] < old['best_score_rank']):
        return None
    # Hiroba's numeric defaults alone cannot prove a badge or crown. Keep a verified
    # score improvement even when the scraper had no corresponding icon.
    stages = evidence.crown_stage(then), evidence.crown_stage(now)
    badges = tuple(evidence.goal_measurement({'factVersion': 1}, item, 'best_score_rank') for item in (then, now))
    gain = new['high_score'] - old['high_score']
    stage = 0 if None in stages else stages[1] - stages[0]
    if stage < 0 or not (gain or stage or (None not in badges and badges[1] > badges[0])):
        return None
    return dict(gain=gain, stage=stage, before=old['high_score'], after=new['high_score'],
                crowns=stages if None not in stages else None, badges=badges if None not in badges else None,
                plays=new['stage_cnt'] - old['stage_cnt'])


def compare(conn, grant, page, size):
    """One page of then and now. The right side is reread from the scores of this very request."""
    starts = _starts(conn, grant)
    found = standings(conn, grant, starts)
    shown = found[(page - 1) * size:page * size]
    live = evidence.capture_many(grant, [chart for _, chart, _, _ in shown]) if shown else {}
    rows = []
    for _, chart, started, then in shown:
        try:
            change = _change(then, live[chart])
        except (KeyError, TypeError):
            continue
        if change and chart in grant.eligible and chart not in grant.ambiguous_charts:
            rows.append(dict(change, chart=chart, started=started,
                             synced=int(evidence.source_time(live[chart]['syncedAt']).timestamp())))
    return dict(rows=rows, total=len(found), tracked=len(starts))
