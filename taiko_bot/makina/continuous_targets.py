"""Persistent recommendation goals: no week, renewal, fixed count or Monday expiry."""
import json
from datetime import datetime

from . import candidates, evidence
from .adaptive import goal_key
from .ledger import encode
from .notices import Notice
from .reason_codes import NoticeCode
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


def _chart(conn, player, chart, start, baseline, observation, *, reset=False):
    previous = conn.execute('SELECT observation FROM practice_observation WHERE player=? AND chart=?',
                            (player, chart)).fetchone()
    if previous is None:
        conn.execute('INSERT INTO practice_observation VALUES(?,?,?,?,?)',
                     (player, chart, start, encode(baseline), encode(observation)))
    elif reset or not evidence._same_player(json.loads(previous[0]), observation):
        conn.execute('UPDATE practice_observation SET started_at=?,baseline=?,observation=? WHERE player=? AND chart=?',
                     (start, encode(baseline), encode(observation), player, chart))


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


def synchronize(conn, grant, pool, now, *, baselines, delivery):
    """New displayed goals may join; rotation or an empty sheet cannot expire old ones."""
    existing = rows(conn, grant.player_id)
    found_targets = {row['goal_key']: row['id'] for row in existing}
    statuses = candidates.action_statuses(grant, (row['spec'].get('action') for row in existing
                                                    if row['status'] in (*ACTIVE, 'completed')))
    watched = set()
    for row in existing:
        if row['status'] in (*ACTIVE, 'completed'):
            reason = candidates.invalid_reason(row['spec'], grant, statuses)
            if reason is None:
                watched.add(row['spec']['chart'])
            elif row['status'] in ACTIVE and reason in TERMINAL_REASONS:
                conn.execute("UPDATE practice_target SET status='invalid',reason=? WHERE id=?", (reason, row['id']))
    number = conn.execute('SELECT MAX(COALESCE((SELECT MAX(id) FROM mission),0),'
                          'COALESCE((SELECT MAX(id) FROM practice_target),0))').fetchone()[0]
    added = set()
    for spec in pool:
        if spec['category'] == 'commission':
            continue
        goal = key(spec)
        if goal in found_targets:
            conn.execute('INSERT OR IGNORE INTO practice_target_exposure VALUES(?,?,?,?)',
                         (found_targets[goal], delivery, spec['action']['actionId'], now))
            continue
        baseline = baselines[spec['chart']]
        if evidence.accept_reason(spec, baseline):
            continue
        number += 1
        found_targets[goal] = number
        added.add(number)
        conn.execute('INSERT INTO practice_target(id,player,goal_key,spec,status,started_at,baseline,created_at,reason) '
                     "VALUES(?,?,?,?,'offered',?,?,?,?)", (number, grant.player_id, key(spec), encode(spec),
                     now, encode(baseline), now, '已建立独立基线，等待新的成绩版本'))
        _chart(conn, grant.player_id, spec['chart'], now, baseline, baseline, reset=spec['chart'] not in watched)
        watched.add(spec['chart'])
        conn.execute('INSERT INTO practice_target_exposure VALUES(?,?,?,?)',
                     (number, delivery, spec['action']['actionId'], now))
    return added


def command(conn, grant, verb, number, now):
    row = conn.execute('SELECT * FROM practice_target WHERE player=? AND id=?', (grant.player_id, number)).fetchone()
    if row is None:
        return Notice(NoticeCode.PRACTICE_NOT_FOUND)
    if row['status'] not in ACTIVE:
        return Notice(NoticeCode.ALREADY_ABANDONED if row['status'] == 'abandoned' else NoticeCode.ALREADY_HANDLED)
    if verb == 'replace':
        return Notice(NoticeCode.EXCHANGE_EMPTY)  # every valid displayed goal is already available
    status = 'abandoned' if verb == 'abandon' else 'accepted'
    conn.execute('UPDATE practice_target SET status=? WHERE id=?', (status, row['id']))
    conn.execute('INSERT INTO continuous_target_action(player,target_id,kind,at,publication) VALUES(?,?,?,?,?)',
                 (grant.player_id, row['id'], verb, now, grant.publication_id))
    return Notice(NoticeCode.ABANDONED if verb == 'abandon' else NoticeCode.ACCEPTED)
