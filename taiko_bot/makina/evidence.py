"""Chart-scoped Makina observations. All clocks refer to native source data."""
import re

from .release_calendar import ANCHOR
from taiko_bot.portfolio.crown import FIELDS as CROWN_FIELDS, next_crown
from taiko_bot.portfolio.outcomes import (
    CUMULATIVE, carry_counter_epochs, goal_state, observe, row_chart_id, source_interval_delta,
    source_time as parse_source_time,
)


def source_time(value):
    # A calendar date or an hour with no minutes cannot locate a play.
    if not isinstance(value, str) or not re.match(r'^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}', value):
        return None
    return parse_source_time(value)


def partial(grant):
    """A delta snapshot may project full-looking rows without certifying the entire source."""
    manifest = getattr(getattr(grant, '_view', None), 'manifest', None) or {}
    current = getattr(grant, 'current', None) or {}
    return bool(manifest.get('partialCurrent') or (current.get('_meta') or {}).get('full') is False
                or current.get('songs_removed'))


def capture_many(grant, chart_ids):
    """Extract the minimum counters needed for a mission from an authorized lease."""
    chart_ids = frozenset(chart_ids)
    current = grant.chart_input(chart_ids) if hasattr(grant, 'chart_input') else grant.current
    observations = observe(current, chart_ids, require_unique=True)
    incomplete = partial(grant)
    if grant.source == 'wahlap':
        # Keep this clock local to Makina. The normal recommendation
        # algorithm and its saved observations remain unchanged.
        for row in current.get('songs') or ():
            if not isinstance(row, dict) or row.get('highscore_datetime') in (None, ''):
                continue
            item = observations.get(row_chart_id(row))
            if item and item['state'] == 'present':
                value = row['highscore_datetime']
                item['bestAt'] = value if source_time(value) is not None else None
    for chart, item in observations.items():
        proof = grant.chart_proofs.get(chart) if grant.source == 'hiroba' else None
        if proof:
            item.update(captureStart=proof['started_at'], verifiedCounters=proof['required_counters'])
        for field in ('syncedAt', 'lastPlayAt', 'captureStart'):
            if field in item and source_time(item[field]) is None:
                item[field] = None
        if 'sourceCrown' in item and not isinstance(item['sourceCrown'], str):
            item['sourceCrown'] = None
        # An explicit partial receipt rules out individual parser values
        # (e.g. two adjacent numbers joined into 89 attempts). They cannot
        # establish or clear a counter floor. A wholly absent receipt can
        # still contradict a later reset, but cannot prove attendance.
        fields = proof['required_counters'] if proof else CUMULATIVE
        item['record'] = {k: item['record'].get(k) if k in fields else None for k in CUMULATIVE}
        if incomplete or chart in grant.ambiguous_charts or item['state'] == 'ambiguous':
            # A projection can keep just the larger conflicting value. It
            # must neither prove a play nor raise the trusted high water.
            item.update(state='ambiguous', record=dict.fromkeys(CUMULATIVE), lastPlayAt=None)
            item.pop('bestAt', None)
        item.update(chart=chart, player=grant.player_id, binding=grant.binding_observation,
                    authority=grant.source, publication=grant.publication_id, sequence=grant.sequence,
                    parent=grant.previous_publication_id, fingerprint=getattr(grant, 'score_object', None) or grant.fingerprint,
                    catalog=grant.catalog_revision, scoreObject=getattr(grant, 'score_object', None),
                    rawChart=grant.raw_chart_ids.get(chart))
    return observations


def capture(candidate, grant):
    chart = candidate['chart']
    return capture_many(grant, [chart])[chart]


def _identified(item):
    return (item['authority'] == item['source']
            and item['source'] in ('wahlap', 'hiroba') and item['player'] == item['sourceAccount']
            and not item['topology'] and bool(item['binding'] and item['publication'] and item['fingerprint'])
            and type(item['sequence']) is int and item['sequence'] >= 0
            and source_time(item['syncedAt']) is not None)


def _same_player(left, right):
    return left['binding'] == right['binding'] and same_source_chart(left, right)


def same_source_chart(left, right):
    """Physical identity only. This cannot authorize a different binding's goal."""
    fields = ('chart', 'player', 'authority', 'source', 'sourceAccount', 'topology')
    if left.get('rawChart') and right.get('rawChart'):
        consistent_id = left['rawChart'] == right['rawChart']
    else:
        consistent_id = left['catalog'] == right['catalog']
    return consistent_id and all(left[k] == right[k] for k in fields)


def _child(left, right):
    return (type(left['sequence']) is int and type(right['sequence']) is int
            and left['sequence'] + 1 == right['sequence'] and right['parent'] == left['publication']
            and left['publication'] != right['publication'])


def score_consistent(previous, current, *, since=None):
    """A dated Wahlap PB may disprove a score change, never substitute for attendance.

    Old rows can carry a years-old PB on every subsequent play. Only a new
    high score has to fit this transition. A one-play delayed sync can use
    its exact matching play clock, just as in endpoint_attendance.
    """
    if current.get('source') != 'wahlap':
        return True
    score = current['record'].get('high_score')
    if current.get('scoreConflict') or (previous and previous.get('scoreConflict')
            and (score or 0) <= (previous['record'].get('high_score') or 0)):
        return False
    if 'bestAt' not in current:
        return True
    if not score:
        return True
    best, end, last = (source_time(current.get(key)) for key in ('bestAt', 'syncedAt', 'lastPlayAt'))
    if best is None or not end or best > end or last and best > last:
        return False
    if not previous or score <= (previous['record'].get('high_score') or 0):
        return True
    if since is not None and int(best.timestamp()) <= since:
        return False
    start = source_time(previous.get('syncedAt'))
    if start and best > start:
        return True
    before, after = (row['record'].get('stage_cnt') for row in (previous, current))
    prior = source_time(previous.get('lastPlayAt'))
    return bool(best == last and prior and prior < best and type(before) is int and type(after) is int
                and after == before + 1)


def available_chart(grant, observation, *, archive=False):
    """Check a fact's physical chart against this grant, independently of the latest score.

    Only internal settlement and album indexing can preserve a complete
    earlier pair while the latest score is missing or ambiguous. Public
    experience queries still require an unambiguous current mapping.
    An unavailable chart, a different known raw identity, or an ambiguous
    endpoint itself still fails closed.
    """
    chart = observation['chart']
    if chart not in grant.eligible:
        return False
    raw, live = observation.get('rawChart'), grant.raw_chart_ids.get(chart)
    if chart not in grant.ambiguous_charts and (not raw or live):
        return raw == live if raw else observation['catalog'] == grant.catalog_revision
    return (archive and live is None and bool(raw) and observation['catalog'] == grant.catalog_revision
            and type(observation['sequence']) is int and observation['sequence'] < grant.sequence
            and _complete_counters(observation))


def _fresh_capture(previous, current):
    if not current.get('captureStart'):
        return False
    start, end = (source_time(v['syncedAt']) for v in (previous, current))
    captured = source_time(current['lastPlayAt'])
    lower = source_time(current.get('captureStart'))
    return (all(t is not None for t in (start, end, lower, captured)) and
            start < lower <= captured <= end and set(current.get('verifiedCounters', [])) == set(CUMULATIVE))


def advance(previous, current):
    """Persist the next baseline even on unknown intervals; never lose a counter floor."""
    new = current.copy()
    if (previous.get('counterFloor') == previous['record'] == new['record']
            and previous['chart'] == new['chart'] and _same_player(previous, new)):
        new['counterFloor'] = previous['counterFloor'].copy()
    else:
        carry_counter_epochs({new['chart']: previous}, {new['chart']: new})
    if _same_player(previous, new):
        # An older signed baseline cannot overrule a newer observation
        # contradicting this score clock. Carry only this negative evidence
        # through identical publications. A verified higher PB can clear it.
        if new.get('source') == 'wahlap' and not score_consistent(previous, new):
            new['scoreConflict'] = True
        # Returning to a previous high water does not erase an observed reset.
        # Old endpoint baselines cannot bridge it; fresh adjacent facts can.
        reset = previous.get('counterResetSequence', 0)
        # A previously played chart disappearing from a full list also
        # interrupts the epoch. An earlier goal baseline must not bridge
        # the deletion through endpoint recovery when a row reappears.
        removed = new['state'] == 'missing' and new.get('counterFloor', {}).get('stage_cnt', 0) > 0
        returning = (previous['record'].get('stage_cnt') or 0) < previous.get('counterFloor', {}).get('stage_cnt', 0)
        if returning or removed or any(type(previous['record'].get(field)) is int and type(new['record'].get(field)) is int
                          and new['record'][field] < previous['record'][field] for field in CUMULATIVE):
            reset = new['sequence']
        if reset:
            new['counterResetSequence'] = reset
    # An archive-only Publication can intervene between two real score
    # updates. Extend the original observation only along a direct edge whose
    # exact native score-object bytes (including its source timing) match.
    same_capture = bool(previous.get('scoreObject') and previous['scoreObject'] == new.get('scoreObject')
                        and _child(previous, new)
                        and _same_player(previous, new))
    if same_capture and previous.get('captureStart'):
        new.update(captureStart=previous['captureStart'], verifiedCounters=previous['verifiedCounters'])
    same_capture = same_capture and previous.get('freshChartSnapshot') and _complete_counters(new)
    # A verified, freshly captured chart after a missing page is a
    # lower bound for the *next* interval. It proves no play in the gap.
    ordered = (_child(previous, new) or (new['source'] == 'hiroba'
               and previous['sequence'] + 1 < new['sequence'] and _complete_counters(new)))
    new['freshChartSnapshot'] = bool((same_capture or _fresh_capture(previous, new))
                                     and _identified(new) and _same_player(previous, new) and ordered)
    return new


def crown_stage(item):
    record = item['record']
    kind = next_crown(record)
    stage = tuple(CROWN_FIELDS).index(kind) if kind else (3 if record.get('dondaful_combo_cnt') else None)
    if item['source'] == 'hiroba':
        # The scraper defaults missing HTML counters to zero. A missing or
        # contradictory source crown cannot certify the starting milestone.
        icon = {'played': 0, 'silver': 1, 'gold': 2, 'dondaful': 3, 'donderfull': 3}
        if icon.get(item.get('sourceCrown')) != stage:
            return None
    return stage


def _complete_counters(item):
    if not _identified(item) or item['state'] != 'present':
        return False
    record = item['record']
    if any(type(record.get(key)) is not int or record[key] < 0 for key in CUMULATIVE):
        return False
    if record['best_score_rank'] > 8:
        return False
    if item['source'] == 'hiroba' and set(item.get('verifiedCounters', [])) != set(CUMULATIVE):
        return False
    return all(record[field] <= record['stage_cnt'] for field in CROWN_FIELDS.values())


def score_floor(item, field='high_score'):
    """Numeric lower bound for comparisons. Never replace a native receipt."""
    value = item['record'].get(field)
    floor = item.get('counterFloor', {}).get(field)
    return max(value, floor) if type(value) is int and type(floor) is int else value


def passed_score_floor(spec, previous):
    """Do not claim the same ordinary threshold again on a recovery edge."""
    predicate = spec.get('predicate') or {}
    if predicate.get('module') not in ('pb', 'flag'):
        return False
    rule = predicate.get('lifecycle') or {}
    field, threshold = rule.get('field'), rule.get('threshold')
    return (field in ('high_score', 'best_score_rank') and type(threshold) is int
            and previous.get('counterFloor', {}).get(field, -1) >= threshold)


def reconfirmed_score(previous, current):
    """An independently timed new best after a score-only rollback.

    Require the actual next Wahlap play, a *strict* gain over every
    regressed score field and an intact play/crown epoch. A restored
    snapshot, an undated PB or any count reset needs a fresh baseline.
    """
    if (not previous.get('counterFloor') or current.get('source') != 'wahlap'
            or not current.get('bestAt') or not _child(previous, current)
            or not _same_player(previous, current) or not _complete_counters(previous)
            or not _complete_counters(current) or previous['fingerprint'] == current['fingerprint']):
        return False
    before, after = previous['record'], current['record']
    fields = ('high_score', 'best_score_rank')
    dropped = {key for key in fields if before[key] < score_floor(previous, key)}
    if not dropped or any(after[key] <= score_floor(previous, key) for key in dropped | {'high_score'}):
        return False
    best, last = source_time(current['bestAt']), source_time(current.get('lastPlayAt'))
    prior = source_time(previous.get('lastPlayAt'))
    if (best is None or best != last or int(best.timestamp()) < ANCHOR
            or best <= source_time(previous['syncedAt'])
            or prior and best <= prior or not score_consistent(previous, current)):
        return False
    counts = {k: v for k, v in previous['counterFloor'].items() if k not in fields}
    return (source_interval_delta(dict(previous, counterFloor=counts), current, current['player']) == 1
            and all(after[key] - before[key] <= 1 for key in CROWN_FIELDS.values()))


def known_unplayed(item):
    # The legacy readers carry neither a complete played-list receipt nor
    # Hiroba difficulty coverage. Missing chart keys cannot establish zero.
    return (_complete_counters(item) and item['source'] == 'wahlap' and not any(item.get('counterFloor', {}).values())
            and all(item['record'][key] == 0 for key in CUMULATIVE))


def goal_measurement(spec, item, field):
    if field in ('best_score_rank', 'high_score') and not score_consistent(None, item):
        return None
    if spec.get('factVersion'):
        from taiko_bot.portfolio.r3_facts import conflicting
        if item.get('state') == 'ambiguous' or conflicting(item['record'], item['source']):
            return None
    value = item['record'].get(field)
    if (field == 'best_score_rank' and item['source'] == 'hiroba'
            and spec.get('factVersion')):
        from sakura_taiko_core.parser.hiroba import BADGE_NAME_TO_RANK
        if BADGE_NAME_TO_RANK.get(item.get('sourceBadge')) != value:
            return None
    return value


def _met(spec, item):
    action = spec['predicate']
    if action['module'] == 'crown':
        stage = crown_stage(item)
        return None if stage is None else stage >= tuple(CROWN_FIELDS).index(action['kind']) + 1
    field = {'flag': 'best_score_rank', 'pb': 'high_score'}.get(action['module'])
    if field and goal_measurement(spec, item, field) is None:
        return None
    return goal_state(action, item['record'])


def _training_without_record(candidate, item):
    # A displayed training goal does not require the player to be new to the
    # chart. A future dated native first observation may prove attendance.
    practice = (candidate['behavior_category'] == 'specialist'
                or (candidate.get('action') or {}).get('kind') == 'explore_chart')
    return (practice and item['source'] == 'wahlap'
            and item['state'] == 'missing' and _identified(item))


def accept_reason(candidate, current_capture):
    item = current_capture
    if candidate.get('raw_chart') and item.get('rawChart') != candidate['raw_chart']:
        return '谱面来源标识已变化'
    if item['chart'] == candidate['chart'] and _training_without_record(candidate, item):
        return None
    if not _complete_counters(item) or item['chart'] != candidate['chart']:
        return '谱面记录或来源不足'
    if candidate['category'] == 'discovery':
        return None if known_unplayed(item) else '未能确认首次游玩的起点'
    if (candidate['behavior_category'] == 'specialist' or candidate['kind'] == 'explore') and known_unplayed(item):
        return None
    if item['record']['stage_cnt'] < 1:
        return '尚无可核验的游玩记录'
    behavior = candidate['behavior_category']
    if behavior == 'score_growth' and (item['record']['high_score'] == 0 or (
            candidate['predicate']['module'] == 'flag' and item['record']['best_score_rank'] == 0)):
        return '成绩起点不足'
    if behavior in ('score_growth', 'crown'):
        already = _met(candidate, item)
        if already is not False:
            return '接受前目标已达成' if already else '目标状态不明'
    return None
