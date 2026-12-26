"""One player's Publication observations and action-bound outcome events."""
from collections.abc import Mapping
from datetime import datetime
from zoneinfo import ZoneInfo

from .crown import FIELDS as CROWN_FIELDS, _count, is_completed
from .outcome_metrics import metrics

__all__ = ['observe', 'carry_counter_epochs', 'source_interval_delta', 'goal_state',
           'source_time', 'settle', 'metrics']

SCORE_FIELDS = ('high_score', 'best_score_rank', 'good_cnt', 'ok_cnt', 'ng_cnt',
                'pound_cnt', 'combo_cnt', 'stage_cnt', *CROWN_FIELDS.values())
CUMULATIVE = ('high_score', 'best_score_rank', 'stage_cnt', *CROWN_FIELDS.values())
GAME_ZONE = ZoneInfo('Asia/Shanghai')


def source_time(value):
    if not isinstance(value, str):
        return None
    try:
        timestamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
    except ValueError:
        return None
    return timestamp if timestamp.tzinfo else timestamp.replace(tzinfo=GAME_ZONE)


def row_chart_id(row):
    # The SLIM projection already has integer keys. Use the exact same
    # positive-integer rule here, keeping booleans and legacy rows on
    # the strict decoder below.
    if type(row) is dict and type(row.get('song_no')) is int and type(row.get('level')) is int:
        song, level = row['song_no'], row['level']
        return f'song:{song}:course:{level}' if song > 0 and level > 0 else None
    if not isinstance(row, Mapping):
        return None
    song = _count(row, 'song_no') if 'song_no' in row else _count(row, 'song_id')
    level = _count(row, 'level')
    return f'song:{song}:course:{level}' if song and level else None


def observe(current, chart_ids, *, require_unique=False, r3=False):
    """Project only requested chart keys; absence and conflicting duplicates stay unknown."""
    meta = current.get('_meta') or {}
    account = str(meta.get('source_account') or meta.get('sourceAccount') or '')
    topology = meta.get('merge_topology') or meta.get('mergeTopology') or []
    provenance = dict(source=str(meta.get('source') or 'unknown'), sourceAccount=account,
                      topology=(sorted(str(x) for x in topology)
                                if isinstance(topology, (tuple, list)) else ['unknown']),
                      syncedAt=meta.get('synced_at'))
    observations = {cid: dict(provenance, state='missing', record={}, lastPlayAt=None)
                    for cid in chart_ids}
    for row in current.get('songs') or ():
        chart = observations.get(row_chart_id(row))
        if chart is None or chart['state'] == 'ambiguous':
            continue
        if r3:
            from .r3_facts import record as verified_record
            row = verified_record(row, provenance['source'])
        record = {key: _count(row, key) for key in SCORE_FIELDS}
        last = row.get('update_datetime')
        if chart['state'] == 'present' and (require_unique or
                (chart['record'], chart['lastPlayAt']) != (record, last)):
            chart.update(state='ambiguous', record={}, lastPlayAt=None)
        else:
            chart.update(state='present', record=record, lastPlayAt=last)
            if require_unique:
                from .r3_facts import conflicting
                if conflicting(row, provenance['source']):
                    chart.update(state='ambiguous', record={}, lastPlayAt=None)
            if require_unique and provenance['source'] == 'hiroba':
                chart['sourceCrown'] = row.get('_hiroba_crown')
                badge = row.get('_hiroba_badge')
                chart['sourceBadge'] = badge if isinstance(badge, str) else None
    return observations


def _same_lineage(old, new):
    return all(old.get(key) == new.get(key) for key in ('source', 'sourceAccount', 'topology'))


def carry_counter_epochs(previous, observations):
    """Keep the per-lineage high water for charts already tracked by this player."""
    for cid, new in observations.items():
        old = previous.get(cid)
        if old is None or not _same_lineage(old, new):
            continue
        floor = {}
        for field in CUMULATIVE:
            values = (old.get('counterFloor', {}).get(field), old['record'].get(field),
                      new['record'].get(field))
            known = [value for value in values if value is not None]
            if known:
                floor[field] = max(known)
        new['counterFloor'] = floor
    return observations


def source_interval_delta(old, new, player):
    if (new['source'] not in ('wahlap', 'hiroba') or new['sourceAccount'] != str(player)
            or new['topology'] or not _same_lineage(old, new)):
        return None
    previous, current = old['record'], new['record']
    a, b = previous.get('stage_cnt'), current.get('stage_cnt')
    if a is None or b is None or (new['source'] == 'hiroba' and min(a, b) == 0):
        # Hiroba substitutes zero for a missing HTML counter.
        return None
    for field in CUMULATIVE:
        left, right = previous.get(field), current.get(field)
        floor = old.get('counterFloor', {}).get(field)
        if floor is not None and left is not None and left < floor:
            # Even a complete return to the previous high water could be a
            # restored snapshot. Establish a fresh comparable baseline first.
            return None
        if left is not None and right is not None and left > right:
            return None
    if a == b and any(previous.get(k) != current.get(k) for k in SCORE_FIELDS):
        # The source observed a correction or incomplete counters.
        return None
    return b - a


def _attempt_window(old, new, player, delivery, as_of):
    delta = source_interval_delta(old, new, player)
    result = dict(sourceIntervalAttempts=delta, postDeliveryAttempts=None, attempted=None)
    sent, end, now = source_time(delivery), source_time(new.get('syncedAt')), source_time(as_of)
    if sent is None or end is None or now is None or not sent < end <= now:
        return result
    if delta == 0:
        return dict(result, postDeliveryAttempts=0, attempted=False)
    if new['source'] != 'wahlap' or new['sourceAccount'] != str(player) or new['topology']:
        return result
    # Wahlap supplies the chart's last update. A multi-play counter interval
    # can straddle delivery. One bounded last play proves attendance, not when
    # each play occurred. Hiroba sets this field to scraper capture time.
    last = source_time(new.get('lastPlayAt'))
    if last is None or last > end or not _same_lineage(old, new):
        return result
    if delta is not None and delta > 0:
        start = source_time(old.get('syncedAt'))
        if start is None or not start < last <= end:
            return result
        if last < sent:
            return dict(result, postDeliveryAttempts=0, attempted=False)
        if last > sent:
            if delta == 1 or sent <= start:
                return dict(result, postDeliveryAttempts=delta, attempted=True)
            return dict(result, attempted=True)
    if (old['state'] == 'missing' and new['state'] == 'present' and last > sent
            and (new['record'].get('stage_cnt') or 0) > 0):
        # A first appearance can include plays preceding this batch.
        return dict(result, attempted=True)
    return result


def goal_state(action, record):
    rule = action.get('lifecycle') or {}
    if action['module'] == 'crown' and action['kind'] in CROWN_FIELDS:
        if is_completed(action['kind'], record):
            return True
        counters = list(CROWN_FIELDS.values())
        relevant = counters[counters.index(CROWN_FIELDS[action['kind']]):]
        return False if all(record.get(key) is not None for key in relevant) else None
    threshold = rule.get('threshold')
    value = record.get(rule.get('field'))
    if type(threshold) is int and value is not None:
        return value >= threshold
    return None


def _partial_progress(action, old, new, improved):
    module = action['module']
    if module in ('pb', 'flag') and improved:
        return {'measure': 'high_score', 'before': old['high_score'], 'after': new['high_score']}
    if module == 'crown':
        kind = action['kind']
        keys = {'full_combo': ('ng_cnt',), 'dondaful_combo': ('ok_cnt', 'ng_cnt')}.get(kind, ())
        if keys and all(row.get(k) is not None for row in (old, new) for k in keys):
            before, after = (sum(row[k] for k in keys) for row in (old, new))
            if after < before:
                return dict(measure='+'.join(keys), before=before, after=after)
    return None


def settle(batch, before, after, source_id, timestamp):
    """Close exposed actions once per batch in the caller's player-scoped transaction."""
    events = []
    for action in batch['deliveredActions']:
        cid = action['chart_id']
        old, new = before[cid], after[cid]
        left, right = old['record'], new['record']
        comparable = _same_lineage(old, new) and old['state'] == new['state'] == 'present'
        a, b = left.get('high_score'), right.get('high_score')
        floor = old.get('counterFloor', {})
        improved = comparable and a is not None and b is not None and b > max(a, floor.get('high_score', a))
        decision = _attempt_window(old, new, batch['playerId'], action.get('deliveredAt'), timestamp)
        missing = batch.get('missingPublications', 0)
        if source_id == batch.get('playerSnapshotId') or missing:
            decision = dict(sourceIntervalAttempts=None, postDeliveryAttempts=None, attempted=None)
        if missing:
            decision['missingPublications'] = missing
        binding = dict(playerId=batch['playerId'], batchId=batch['batchId'], actionId=action['actionId'],
                       chartId=cid, module=action['module'], sourceId=source_id, timestamp=timestamp)
        def record(event_type, payload):
            events.append(dict(binding, eventType=event_type, payload=payload))

        if (decision['sourceIntervalAttempts'] or 0) > 0 or decision['attempted'] is True:
            record('AttemptRecorded', dict(decision, evidence='chart-counter', source=new['source']))
        if improved:
            record('ScoreImproved', dict(previousPB=a, currentPB=b))
        was_met, is_met = goal_state(action, left), goal_state(action, right)
        achieved = (comparable and was_met is False and is_met is True
                    and goal_state(action, floor) is not True)
        changed = comparable and left != right
        newly_observed = _same_lineage(old, new) and old['state'] == 'missing' and new['state'] == 'present'
        progress = _partial_progress(action, left, right, improved) if comparable and was_met is False else None
        if progress and not achieved:
            record('GoalProgressed', progress)
        record('GoalAchieved' if achieved else 'GoalSuperseded',
               dict(decision, observedScoreUpdate=bool(changed or newly_observed),
                    newlyObserved=newly_observed, measurable=bool((action.get('lifecycle') or {}).get('field')),
                    previousGoalMet=was_met, currentGoalMet=is_met))
    return events
