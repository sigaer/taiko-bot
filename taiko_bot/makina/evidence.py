"""Chart-scoped Makina observations. All clocks refer to native source data."""
from datetime import datetime
import re
from .reason_codes import reason_code

from taiko_bot.portfolio.acceptance import digest
from taiko_bot.portfolio.crown import FIELDS as CROWN_FIELDS, next_crown
from taiko_bot.portfolio.outcomes import (
    CUMULATIVE, carry_counter_epochs, goal_state, observe, source_interval_delta, source_time as parse_source_time,
)


def source_time(value):
    # A calendar date or an hour with no minutes cannot locate a play.
    if not isinstance(value, str) or not re.match(r'^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}', value):
        return None
    return parse_source_time(value)


def capture_many(grant, chart_ids):
    """Extract the minimum counters needed for a mission from an authorized lease."""
    observations = observe(grant.current, chart_ids, require_unique=True)
    for chart, item in observations.items():
        proof = grant.chart_proofs.get(chart) if grant.source == 'hiroba' else None
        if proof:
            item.update(captureStart=proof['started_at'], verifiedCounters=proof['required_counters'])
        for field in ('syncedAt', 'lastPlayAt', 'captureStart'):
            if field in item and source_time(item[field]) is None:
                item[field] = None
        if 'sourceCrown' in item and not isinstance(item['sourceCrown'], str):
            item['sourceCrown'] = None
        item['record'] = {field: item['record'].get(field) for field in CUMULATIVE}
        if chart in grant.ambiguous_charts:
            item['state'] = 'ambiguous'
        item.update(chart=chart, player=grant.player_id, binding=grant.binding_observation,
                    authority=grant.source, publication=grant.publication_id, sequence=grant.sequence,
                    parent=grant.previous_publication_id, fingerprint=grant.fingerprint,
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
    fields = ('chart', 'player', 'binding', 'authority', 'source', 'sourceAccount', 'topology')
    if left.get('rawChart') and right.get('rawChart'):
        consistent_id = left['rawChart'] == right['rawChart']
    else:
        consistent_id = left['catalog'] == right['catalog']
    return consistent_id and all(left[k] == right[k] for k in fields)


def _child(left, right):
    return (type(left['sequence']) is int and type(right['sequence']) is int
            and left['sequence'] + 1 == right['sequence'] and right['parent'] == left['publication']
            and left['publication'] != right['publication'])


def _clock(value):
    return value if isinstance(value, datetime) and value.tzinfo else source_time(value)


def _fresh_capture(previous, current):
    start, end = (source_time(v['syncedAt']) for v in (previous, current))
    captured = source_time(current['lastPlayAt'])
    lower = source_time(current.get('captureStart'))
    return (all(t is not None for t in (start, end, lower, captured)) and
            start < lower <= captured <= end and set(current.get('verifiedCounters', [])) == set(CUMULATIVE))


def advance(previous, current):
    """Persist the next baseline even on unknown intervals; never lose a counter floor."""
    new = current.copy()
    carry_counter_epochs({new['chart']: previous}, {new['chart']: new})
    # An archive-only Publication can intervene between two real score
    # updates. Extend the original observation only along a direct edge whose
    # exact native score-object bytes (including its source timing) match.
    same_capture = bool(previous.get('scoreObject') and previous['scoreObject'] == new.get('scoreObject')
                        and previous['fingerprint'] == new['fingerprint'] and _child(previous, new)
                        and _same_player(previous, new))
    if same_capture and previous.get('captureStart'):
        new.update(captureStart=previous['captureStart'], verifiedCounters=previous['verifiedCounters'])
    same_capture = same_capture and previous.get('freshChartSnapshot') and _complete_counters(new)
    new['freshChartSnapshot'] = bool(_identified(new) and _same_player(previous, new) and _child(previous, new)
                                     and (same_capture or _fresh_capture(previous, new)))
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


def known_unplayed(item):
    # The legacy readers carry neither a complete played-list receipt nor
    # Hiroba difficulty coverage. Missing chart keys cannot establish zero.
    return (_complete_counters(item) and item['source'] == 'wahlap'
            and all(item['record'][key] == 0 for key in CUMULATIVE))


def _met(spec, item):
    action = spec['predicate']
    if action['module'] == 'crown':
        stage = crown_stage(item)
        return None if stage is None else stage >= tuple(CROWN_FIELDS).index(action['kind']) + 1
    return goal_state(action, item['record'])


def _training_without_record(candidate, item):
    # A displayed training goal does not require the player to be new to the
    # chart. A future dated native first observation may prove attendance.
    return (candidate['behavior_category'] == 'specialist' and item['source'] == 'wahlap'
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
    if candidate['behavior_category'] == 'specialist' and known_unplayed(item):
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


def superseded_reason(candidate, grant):
    item = capture(candidate, grant)
    if (not _complete_counters(item) or item['source'] != candidate['source']
            or (candidate.get('raw_chart') and item['rawChart'] != candidate['raw_chart'])):
        return None
    if candidate['category'] == 'discovery' and item['record']['stage_cnt'] > 0:
        return '接受前已有游玩记录'
    if candidate['behavior_category'] in ('score_growth', 'crown') and _met(candidate, item) is True:
        return '接受前目标已达成'
    return None


def window_exhausted(candidate, accepted, latest, week_end):
    if not (_complete_counters(latest) and _same_player(accepted, latest) and latest['chart'] == candidate['chart']):
        return False
    key = 'lastPlayAt' if latest['source'] == 'wahlap' else 'syncedAt'
    clock = source_time(latest[key])
    return clock is not None and _clock(week_end) <= clock <= source_time(latest['syncedAt'])


def normalize(candidate, accepted, previous, current, accepted_at, week_start, week_end, now, resumed=None):
    """Verify one interval. A B-grade result never carries an exact play time or count.

    `resumed` is given for a practice continued from an earlier week: the end
    of the week that last held it. That week pays what was played before this
    instant, and the continued practice what was played from it on, so no play
    falls between two weeks and none is paid by both.
    """
    def result(reason, grade='Unknown', achieved=False, occurred=None):
        crown = achieved and candidate['behavior_category'] == 'crown'
        stages = [i for i, key in enumerate(CROWN_FIELDS.values(), 1)
                  if crown and previous['record'][key] == 0 and current['record'][key] > 0]
        return dict(grade=grade, achieved=achieved, reason=reason, reason_code=reason_code(reason).value,
                    reference=digest([current['player'], current['chart'], previous['publication'], current['publication']]),
                    interval_start=previous.get('captureStart') if grade == 'B' else None,
                    interval_end=current['syncedAt'] if grade == 'B' else None,
                    occurred_at=occurred.isoformat() if occurred else None,
                    observed_crown=crown_stage(current) if crown else None, observed_crowns=stages)

    accepted_at, week_start, week_end, now = map(_clock, (accepted_at, week_start, week_end, now))
    opened = accepted_at if resumed is None else _clock(resumed)
    if (None in (accepted_at, opened, week_start, week_end, now) or not accepted_at < week_end
            or not (week_start <= accepted_at if resumed is None else accepted_at < opened <= week_start)
            or accept_reason(candidate, accepted)):
        return result('接受基线无效')
    training_first = (_training_without_record(candidate, accepted)
                      and _training_without_record(candidate, previous) and not previous.get('counterFloor'))
    if (not all(_same_player(accepted, item) for item in (previous, current)) or not _complete_counters(current)
            or not (training_first or _complete_counters(previous))):
        return result('来源不一致或目标记录不完整')
    if not _child(previous, current) or current['fingerprint'] == previous['fingerprint']:
        return result('Publication 区间不连续')
    start, end, initial = (source_time(item['syncedAt']) for item in (previous, current, accepted))
    if not (initial <= accepted_at and initial <= start < end <= now):
        return result('同步时段无法核验')
    # stage_cnt == 1 and a dated play can prove training without claiming
    # anything about the missing row in the previous source scope.
    if training_first:
        delta = 1 if current['record']['stage_cnt'] == 1 else None
    else:
        delta = source_interval_delta(previous, current, current['player'])
    if delta is None or delta <= 0:
        return result('缺少有效的累计演奏次数增量')
    if not training_first and any(current['record'][key] - previous['record'][key] > delta
                                  for key in CROWN_FIELDS.values()):
        return result('皇冠计数与演奏次数冲突')

    occurred = None
    behavior = candidate['behavior_category']
    if current['source'] == 'hiroba':
        if (previous['publication'] == accepted['publication'] or not previous.get('freshChartSnapshot')
                or not _fresh_capture(previous, current) or not accepted_at < start < end < week_end
                or (resumed is not None and end < opened)
                or source_time(previous.get('captureStart')) is None
                or not accepted_at < source_time(previous['captureStart']) <= start):
            return result('广场需要接受后同周的两次连续完整谱面快照')
        grade = 'B'
    else:
        occurred = source_time(current['lastPlayAt'])
        previous_play = source_time(previous['lastPlayAt'])
        if (occurred is None or occurred > end or not occurred < week_end
                or not (accepted_at < occurred if resumed is None else opened <= occurred)
                or (previous_play is not None and occurred <= previous_play)
                or (occurred <= start and (previous_play is None or delta != 1))):
            return result('国行游玩时间超出可核验时段')
        if behavior in ('score_growth', 'crown') and delta > 1 and (
                previous_play is None or previous_play < accepted_at):
            return result('多次游玩的成绩变更可能早于接受')
        grade = 'A'

    if behavior == 'discovery':
        if not known_unplayed(previous) or current['record']['stage_cnt'] != 1:
            return result('首次游玩时间无法单独核验')
        achieved = True
    elif behavior in ('replay', 'specialist'):
        achieved = True
    else:
        achieved = _met(candidate, previous) is False and _met(candidate, current) is True
    return result('已验证目标' if achieved else '目标尚未迁移', grade, achieved, occurred)
