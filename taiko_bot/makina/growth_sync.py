"""Durable settlement watermark and retry queue, updated in the same transaction as facts."""
import json

from taiko_bot.portfolio.acceptance import digest
from taiko_bot.portfolio.inputs import stamp
from taiko_bot.runtime.request_timing import measured, phase
from . import achievements, features, first_delivery, legacy, memories, memory_window, practice_changes
from .continuous_settlement import settle
from .continuous_targets import adopt
from .ledger import encode, observe_player, publication
from .sheet_delivery import pending_deliveries, recover
from .weekly_budget import ensure_week, resume_after_rollback

VERSION = 'durable-goals/6'


class StaleEvaluation(Exception):
    """Another writer has already evaluated this account at a later time."""


def version(grant):
    return encode([publication(grant), grant.binding_observation, VERSION])


def cursor(conn, player):
    return conn.execute('SELECT * FROM practice_sync_cursor WHERE player=?', (player,)).fetchone()


def _old_binary(current):
    if not current:
        return False
    try:
        return json.loads(current['version'])[-1] != VERSION
    except (TypeError, KeyError, IndexError, ValueError):
        return False


def _delivery_id(conn, player):
    return conn.execute('SELECT COALESCE(MAX(delivery),0) FROM practice_delivery_sync WHERE player=?', (player,)).fetchone()[0]


def _archive_scope(grant):
    # These stores publish immutable children by atomic insertion. Directory
    # stamps change when an unavailable receipt/object is restored.
    view = getattr(grant, '_view', None)
    if not view:
        return ''
    if getattr(view.store, 'repository', None) is not None:
        from da2.growth import evidence_version
        return encode([grant.publication_id, evidence_version(grant.player_id),
                       grant._batch.cursor() if grant._batch else None])
    paths = [view.store.commits, view.store.objects, view.store.base / 'practice-evidence.sqlite3']
    if grant._batch:
        paths.append(grant._batch.path)
    if grant._makina_root and grant.source == 'hiroba':
        paths.append(grant._makina_root / 'hiroba-observations' / digest(grant.player_id))
    signatures = []
    for path in paths:
        try:
            signatures.append(stamp(path))
        except FileNotFoundError:
            signatures.append(None)
    return encode(signatures)


def due(conn, grant, current, now, week):
    if current is None or current['version'] != version(grant) or current['week'] != week:
        return True
    if current['next_grace'] is not None and current['next_grace'] <= now:
        return True
    if current['delivery'] != _delivery_id(conn, grant.player_id):
        return True
    if current['retry_scope'] and current['retry_scope'] != _archive_scope(grant):
        return True
    return bool(pending_deliveries(conn, grant))


@measured("makina.recover_deliveries")
def receive(conn, grant, now, *, changes=None):
    # All acknowledged sheets up to this point are consumed in ID order. The
    # independent goal replay queue survives a crash before the next settlement.
    if not (changes and changes.cursor):
        changes = practice_changes.enroll(conn, grant, now, recheck=changes is not None) or changes
    adopt(conn, grant, now)
    added = recover(conn, grant, now, changes=changes)
    current = cursor(conn, grant.player_id)
    # Enrolling the same physical chart writes LEAST(old, live) every
    # time. A new goal, restored outbox, catalog or version may add keys.
    refresh = current is None or current['retry_scope']
    if not refresh:
        try:
            version_key = json.loads(current['version'])
            refresh = (version_key[0]['catalog'] != grant.catalog_revision or
                       version_key[-1] != VERSION)
        except (KeyError, TypeError, IndexError, ValueError):
            refresh = True
    if (refresh or added) and hasattr(grant, 'retain_practice'):
        query = ("SELECT json_extract(spec,'$.chart') FROM practice_target WHERE player=? "
                 "AND status IN ('offered','accepted','completed')")
        args = (grant.player_id,)
        if not refresh:
            query += ' AND id IN (SELECT value FROM json_each(?))'
            args += (encode(sorted(added)),)
        charts = {row[0] for row in conn.execute(query, args)}
        if charts:
            grant.retain_practice(charts)
    conn.executemany('INSERT INTO practice_pending_goal VALUES(?,?)',
                     ((grant.player_id, number) for number in added))
    return changes


def _new_credits(conn, player, after_id, week):
    """Count only newly inserted rewards inside this settlement's writer transaction."""
    start = end = None
    growth = exp = sand = bond = goal = extra = tier_exp = tier_sand = 0
    other_week = False
    for row in conn.execute(
            'SELECT id,week,kind,exp,sand,bond,raw FROM reward WHERE player=? AND id>? '
            'AND (raw<>0 OR exp<>0 OR sand<>0 OR bond<>0) ORDER BY id', (player, after_id)):
        start, end = start or row['id'], row['id']
        other_week |= row['week'] != week
        exp += row['exp']
        sand += row['sand']
        bond += row['bond']
        if row['kind'] == 'PracticeReward':
            growth += row['raw']
        elif row['kind'] == 'GoalReward':
            goal += row['exp']
        elif row['kind'] == 'WeeklyExtra':
            extra += row['exp']
        elif row['kind'] in ('WeeklyTier', 'CompensationTier'):
            tier_exp += row['exp']
            tier_sand += row['sand']
    if start is not None:
        return dict(ids=(start, end), growth=growth, exp=exp, sand=sand, bond=bond, goal=goal, extra=extra, late=other_week,
                    tier_exp=tier_exp, tier_sand=tier_sand)


@measured("makina.growth_sync")
def synchronize(conn, grant, current, week, now, rules, policy, prepared=None, *, changes=None, feedback=False, show_rewards=False):
    player = grant.player_id
    new = not conn.execute('SELECT 1 FROM player WHERE player=?', (player,)).fetchone()
    observe_player(conn, grant, now)
    first = conn.execute('SELECT snapshot FROM practice_first_grant WHERE player=?', (player,)).fetchone()
    new = new or first is not None
    legacy_state = legacy.reconcile(conn, grant, now, new_player=new, initial=json.loads(first[0]) if first else None)
    if first:
        conn.execute('DELETE FROM practice_first_grant WHERE player=?', (player,))
    older = _old_binary(current)
    restored = resume_after_rollback(conn, player, week) if older else ()
    if older or (current is None and not new):
        # A writer predating the projection can confirm a first delivery
        # without leaving it pending. Re-seek the original receipts once.
        conn.execute("DELETE FROM makina_progress WHERE player=? AND kind='account' AND name='delivery'", (player,))
    ensure_week(conn, grant, week, now, rules, policy)
    changes = receive(conn, grant, now, changes=changes)
    pending = {r[0] for r in conn.execute('SELECT target FROM practice_pending_goal WHERE player=?', (player,))}
    if feedback:
        before = conn.execute('SELECT COALESCE(MAX(id),0) FROM practice_event WHERE player=?', (player,)).fetchone()[0]
    if feedback or show_rewards:
        paid = conn.execute('SELECT COALESCE(MAX(id),0) FROM reward WHERE player=?', (player,)).fetchone()[0]
    settled = settle(conn, grant, now, rules, policy, recovered=pending, restored=restored,
                     award_since=current['evaluated_at'] if current else None, prepared=prepared, changes=changes)
    with phase("makina.achievements"):
        counts, unlocked, added = achievements.reconcile(conn, player, week, now, rules, legacy=new, incremental=True)
    with phase('makina.album'):
        prior_counts = json.loads(current['counts']) if current and not older else None
        window = memory_window.Window(conn, player, prior_counts=prior_counts)
        new_memories = memories.reconcile(conn, player, counts, rules, window=window)
    grace = conn.execute('SELECT MIN(grace_end) FROM cycle WHERE player=? AND grace_end>?', (player, now)).fetchone()[0]
    remaining = conn.execute('SELECT 1 FROM practice_pending_goal WHERE player=? UNION ALL '
                             'SELECT 1 FROM practice_evidence_gap WHERE player=? LIMIT 1', (player, player)).fetchone()
    retry_scope = _archive_scope(grant) if remaining or settled['retry'] else ''
    delivery = _delivery_id(conn, player)
    if current and current['delivery'] != delivery:
        # A separate delivery-only transaction, including one by a prior
        # binary, does not write the score cursor or its version.
        first_delivery.refresh(conn, player, received=delivery)
    conn.execute('INSERT INTO practice_sync_cursor VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(player) DO UPDATE SET '
                 'version=excluded.version,week=excluded.week,evaluated_at=excluded.evaluated_at,'
                 'next_grace=excluded.next_grace,delivery=excluded.delivery,counts=excluded.counts,retry_scope=excluded.retry_scope',
                 (player, version(grant), week, now, grace, delivery, encode(counts), retry_scope))
    state = dict(settled=settled['confirmed'], legacy=legacy_state, achievement_counts=counts, unlocked=unlocked,
                 added=added, new_memories=new_memories, album_window=window)
    features.settle(conn, grant, now, state)
    state.pop('album_window').save()
    if feedback or show_rewards:
        state['credits'] = _new_credits(conn, player, paid, week)
        if prior_counts:
            state['promotions'] = [key for key in ('makina_level', 'bond_level')
                                   if key in prior_counts and counts[key] > prior_counts[key]]
    if feedback:
        if settled['confirmed']:
            from .shared_experience import new_play_summary
            state['fresh_plays'], state['multiple_plays'] = new_play_summary(conn, grant, before, now)
            state['new_plays'] = len(state['fresh_plays'])
    return state


def cached(conn, player, current, page_name):
    unlocked = dict(conn.execute('SELECT achievement_id,legacy_verified FROM achievement_unlock WHERE player=?', (player,)))
    return dict(settled=0, achievement_counts=json.loads(current['counts']), unlocked=unlocked, added=[], new_memories=[],
                legacy=legacy.read(conn, player) if page_name in (None, '主页', '聊聊', '履历', '履历详情', '履历成就') else {})
