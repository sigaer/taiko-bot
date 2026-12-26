"""Persistent recommendation goals: no week, renewal, fixed count or Monday expiry."""
import json
from datetime import datetime

from . import candidates, evidence, practice_gaps
from .adaptive import goal_key
from .ledger import encode
from .release_calendar import ANCHOR
from taiko_bot.portfolio.acceptance import digest

ACTIVE = ('offered', 'accepted')
TERMINAL_REASONS = {'谱面已下架', '证据来源已变更', '谱面来源标识已变化', '原推荐动作已撤销'}


def key(spec):
    return digest([goal_key(spec), spec['source'], spec.get('raw_chart')])


def rows(conn, player):
    result = []
    for row in conn.execute('SELECT * FROM practice_target WHERE player=? ORDER BY id', (player,)):
        result.append(dict(row, spec=json.loads(row['spec'])))
    return result


def independent_since(changes, now):
    """A processed delivery can predate both the new policy and this binding's first visit."""
    if changes and changes.cursor and not changes.gap and now >= ANCHOR:
        return json.loads(changes.cursor)['start']


def _before_start(changes, since):
    """Seek retired goals only for changed charts the independent cursor cannot yet cover.

    A late Publication can prove an earlier play. A Hiroba interval belongs
    to the old observer if its lower bound predates independent coverage.
    The usual attendance, issuer and source checks still decide every claim.
    """
    from .continuous_evidence import _stamp
    if since is None:
        return set()
    charts = set()
    for window in (changes.live, *changes.recoveries, *(w for w, _, _ in changes.shelf.windows)):
        for previous, current in window.edges:
            count = current['record'].get('stage_cnt')
            before = previous['record'].get('stage_cnt')
            if type(count) is not int or count <= 0 or (type(before) is int and count <= before):
                continue
            at = _stamp(previous.get('captureStart') if current['source'] == 'hiroba' else current.get('lastPlayAt'))
            if at is not None and at <= since:
                charts.add(current['chart'])
    return charts


def _completed(conn, player, charts):
    """Bound the (player, chart, kind) probes even when crossing many weeks at once."""
    names = sorted(charts)
    for offset in range(0, len(names), 250):
        part = names[offset:offset + 250]
        marks = ','.join('?' for _ in part)
        yield from (row[0] for row in conn.execute(
            f"SELECT target_id FROM practice_event WHERE player=? AND kind='goal' AND chart IN ({marks}) "
            "AND target_id IS NOT NULL", (player, *part)))


def _watch(conn, player, independent, *, earlier=()):
    from . import goal_rewards, progress_index
    if not independent:
        return None
    state = progress_index._cursor(conn, player)
    if not state or state['last_event'] is None:
        return None
    # A rolled-back binary can append genuine goal passes but cannot
    # update this index. Include only its unprocessed tail.
    watch = state['watch']
    for fact in goal_rewards.facts(conn, player, after=state['last_event']):
        progress_index.watch_goal(watch, fact)
    # A hole in one chart's history is not a reason to reopen every
    # completed goal. Its original watchers alone can repair that hole.
    targets = {int(key): reached for key, reached in watch.items()}
    gaps = conn.execute('SELECT chart FROM practice_evidence_gap WHERE player=?', (player,))
    charts = set(earlier).union(chart for chart, in gaps)
    # A missing derived bucket cannot turn an already-golden goal into
    # another paid upgrade. Recheck only the relevant immutable receipts.
    numbers = sorted(set(_completed(conn, player, charts)))
    for offset in range(0, len(numbers), 250):
        part = numbers[offset:offset + 250]
        gold = {f['target'] for f in goal_rewards.facts(conn, player, targets=part) if f['gold']}
        targets.update((number, number in gold) for number in part)
    return targets


def live_rows(conn, player, watch, columns):
    query = ('SELECT ' + columns + ' FROM practice_target t WHERE t.player=? AND t.baseline IS NOT NULL')
    if watch is None:
        yield from conn.execute(query + " AND t.status IN ('offered','accepted','completed') ORDER BY t.id", (player,))
        return
    active = query + " AND t.status IN ('offered','accepted')"
    args = (player,)
    if watch:
        active += ' UNION ALL ' + query + " AND t.status='completed' AND t.id IN (SELECT value FROM json_each(?))"
        args += (player, encode(list(watch)))
    yield from conn.execute(active, args)


def settling(conn, player, *, since, changes, disputed=()):
    """Seek live targets and the few passes that can still change."""
    from . import goal_rewards
    watch = _watch(conn, player, since is not None, earlier=_before_start(changes, since))
    if watch is None:
        # Without the independent chart cursor, completed goals are still
        # the only observers for a repeated play.
        gold = {fact['target'] for fact in goal_rewards.facts(conn, player) if fact['gold']}
    else:
        gold = {key for key, reached in watch.items() if reached}
        for number in disputed:
            watch.setdefault(number, False)
    return [dict(row, spec=json.loads(row['spec']), gold=row['id'] in gold)
            for row in sorted(live_rows(conn, player, watch, 't.*'), key=lambda r: r['id'])]


def close_preexisting(conn, target, current):
    """Do not let a later stalled replay turn a pre-delivery PB into a pass."""
    from .continuous_evidence import met_before_delivery
    if (target['status'] not in ACTIVE or not met_before_delivery(
            target['spec'], json.loads(target['baseline']), current, target['started_at'])):
        return False
    invalidate_early(conn, target)
    return True


def invalidate_early(conn, target):
    conn.execute("UPDATE practice_target SET status='invalid',completed_at=NULL,grade='',reason=? WHERE id=?",
                 ('首次达标的时间不晚于目标送达，无法计作目标达成', target['id']))
    conn.execute('DELETE FROM practice_pending_goal WHERE target=? AND player=?',
                 (target['id'], target['player']))
    target['status'] = 'invalid'


def _chart(conn, player, chart, start, baseline, observation, *, reset=False, through=None):
    previous = conn.execute('SELECT observation FROM practice_observation WHERE player=? AND chart=?',
                            (player, chart)).fetchone()
    if previous is None:
        conn.execute('INSERT INTO practice_observation VALUES(?,?,?,?,?)',
                     (player, chart, start, encode(baseline), encode(observation)))
        return observation
    prior = json.loads(previous[0])
    switch = not evidence._same_player(prior, observation)
    if not switch and not reset:
        return prior
    observation = practice_gaps.rotate(prior, observation, through=through)
    if switch:
        conn.execute('UPDATE practice_observation SET started_at=?,baseline=?,observation=? WHERE player=? AND chart=?',
                     (start, encode(baseline), encode(observation), player, chart))
    else:
        # A new card starts at its own immutable practice_target.baseline.
        # Only move the chart's read cursor. Earlier verified practice and
        # the growth comparison still need the original chart observation.
        conn.execute('UPDATE practice_observation SET observation=? WHERE player=? AND chart=?',
                     (encode(observation), player, chart))
    return observation


def adopt(conn, grant, now):
    player = grant.player_id
    if conn.execute('SELECT 1 FROM continuous_adoption WHERE player=?', (player,)).fetchone():
        return
    for old in conn.execute("SELECT * FROM mission WHERE player=? AND status IN ('offered','accepted','expired') "
                            'AND baseline IS NOT NULL ORDER BY id', (player,)).fetchall():
        spec = json.loads(old['spec'])
        if old['accepted_at'] is None:
            continue
        started = old['accepted_at']
        if old['status'] != 'accepted':
            batch = getattr(grant, '_batch', None)
            sent = batch.legacy_delivery_time(spec['action']) if batch and spec.get('action') else None
            if sent is None:
                continue  # Old offered rows could have been generated before a failed send.
            started = max(started, int(datetime.fromisoformat(sent).timestamp()))
        status = 'accepted' if old['status'] == 'accepted' else 'offered'
        conn.execute('INSERT INTO practice_target(id,player,goal_key,spec,status,started_at,baseline,created_at,legacy_id,reason,grade) '
                     'VALUES(?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(player,goal_key) DO NOTHING',
                     (old['id'], player, key(spec), old['spec'], status, started, old['baseline'],
                      old['accepted_at'], old['id'], old['reason'], old['grade']))
        _chart(conn, player, spec['chart'], started, json.loads(old['baseline']),
               json.loads(old['observation'] or old['baseline']))
    conn.execute('INSERT INTO continuous_adoption VALUES(?,?)', (player, now))


def _held(conn, grant, charts, retire_at, changes):
    """Only a still-observed goal on an incoming chart can preserve its older chart cursor."""
    from . import practice_changes
    player = grant.player_id
    if not charts:
        return
    # Each completed target has its immutable goal fact. Seek by (player,chart,kind)
    # instead of decoding every completed target from every prior sheet.
    numbers = set(_completed(conn, player, charts))
    if not numbers:
        return
    raw = practice_changes.cursor(conn, grant) if retire_at is not None else None
    if raw:
        anchor = json.loads(raw)
        if (not (changes and changes.gap)
                and anchor.get('enrolled', retire_at) < retire_at and anchor.get('catalog') == grant.catalog_revision
                and anchor.get('publication') in (grant.publication_id, grant.previous_publication_id)):
            # The independent cursor takes over at its own start. Earlier
            # pending practice still needs the old chart observation.
            earlier = _before_start(changes, anchor['start']) if changes else set()
            watch = _watch(conn, player, True, earlier=earlier.intersection(charts))
            if watch is not None:
                numbers.intersection_update(watch)
    if numbers:
        yield from conn.execute("SELECT id,spec,status FROM practice_target WHERE player=? AND status='completed' "
                                "AND id IN (SELECT value FROM json_each(?))", (player, encode(sorted(numbers))))


def active_charts(conn, grant):
    """Recheck revocation on all open cards once for this delivery transaction."""
    return _watched(conn, grant, conn.execute("SELECT id,spec,status FROM practice_target WHERE player=? "
                                              "AND status IN ('offered','accepted')", (grant.player_id,)))


def _watched(conn, grant, rows):
    existing = [dict(row, spec=json.loads(row['spec'])) for row in rows]
    statuses = candidates.action_statuses(grant, (row['spec'].get('action') for row in existing))
    watched = set()
    for row in existing:
        reason = candidates.invalid_reason(row['spec'], grant, statuses)
        if reason in (None, candidates.UNCERTAIN_SHELF):
            watched.add(row['spec']['chart'])
        elif row['status'] in ACTIVE and reason in TERMINAL_REASONS:
            conn.execute("UPDATE practice_target SET status='invalid',reason=? WHERE id=?", (reason, row['id']))
    return watched


def synchronize(conn, grant, pool, now, *, baselines, delivery, review, active):
    """New displayed goals may join; rotation or an empty sheet cannot expire old ones."""
    goals = [(key(spec), spec) for spec in pool if spec['category'] != 'commission']
    keys = sorted({goal for goal, _ in goals})
    marks = ','.join('?' for _ in keys)
    found_targets = dict(conn.execute(
        f'SELECT goal_key,id FROM practice_target WHERE player=? AND goal_key IN ({marks})',
        (grant.player_id, *keys))) if keys else {}
    charts = sorted({spec['chart'] for goal, spec in goals if goal not in found_targets})
    untrusted = review.untrusted(charts, baselines)
    # A delayed acknowledgement must not rewind a chart to an older publication.
    fresh = now >= ANCHOR and all(baselines[c]['publication'] == grant.publication_id for c in charts)
    watched = _watched(conn, grant, _held(conn, grant, charts, now if fresh else None, review.window))
    number = conn.execute('SELECT COALESCE(MAX(id),0) FROM (SELECT MAX(id) AS id FROM mission '
                          'UNION ALL SELECT MAX(id) AS id FROM practice_target) ids').fetchone()[0]
    added = set()
    for goal, spec in goals:
        if goal in found_targets:
            conn.execute('INSERT INTO practice_target_exposure VALUES(?,?,?,?) ON CONFLICT DO NOTHING',
                         (found_targets[goal], delivery, spec['action']['actionId'], now))
            continue
        baseline = baselines[spec['chart']]
        if spec['chart'] in untrusted or evidence.accept_reason(spec, baseline):
            continue
        number += 1
        found_targets[goal] = number
        added.add(number)
        conn.execute('INSERT INTO practice_target(id,player,goal_key,spec,status,started_at,baseline,created_at,reason) '
                     "VALUES(?,?,?,?,'offered',?,?,?,?)", (number, grant.player_id, goal, encode(spec),
                     now, encode(baseline), now, '已建立独立基线，等待新的成绩版本'))
        _chart(conn, grant.player_id, spec['chart'], now, baseline, baseline,
               reset=spec['chart'] not in active and spec['chart'] not in watched)
        active.add(spec['chart'])
        conn.execute('INSERT INTO practice_target_exposure VALUES(?,?,?,?)',
                     (number, delivery, spec['action']['actionId'], now))
    return added
