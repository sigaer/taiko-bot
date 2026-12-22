"""Durable settlement watermark and retry queue, updated in the same transaction as facts."""
import json

from taiko_bot.portfolio.acceptance import digest
from taiko_bot.portfolio.inputs import stamp
from taiko_bot.runtime.request_timing import measured, phase
from . import achievements, legacy, memories
from .continuous_settlement import settle
from .continuous_targets import adopt
from .ledger import encode, observe_player, publication
from .sheet_delivery import pending_deliveries, recover
from .weekly_budget import ensure_week


def version(grant):
    return encode([publication(grant), grant.binding_observation, 'durable-goals/3'])


def cursor(conn, player):
    return conn.execute('SELECT * FROM practice_sync_cursor WHERE player=?', (player,)).fetchone()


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
def receive(conn, grant, now):
    # All acknowledged sheets up to this point are consumed in ID order. The
    # independent goal replay queue survives a crash before the next settlement.
    adopt(conn, grant, now)
    added = recover(conn, grant, now)
    if hasattr(grant, 'retain_practice'):
        charts = {row[0] for row in conn.execute(
            "SELECT json_extract(spec,'$.chart') FROM practice_target WHERE player=? "
            "AND status IN ('offered','accepted','completed')", (grant.player_id,))}
        if charts:
            grant.retain_practice(charts)
    conn.executemany('INSERT INTO practice_pending_goal VALUES(?,?)',
                     ((grant.player_id, number) for number in added))


@measured("makina.growth_sync")
def synchronize(conn, grant, current, week, now, rules, policy, prepared=None):
    player = grant.player_id
    new = not conn.execute('SELECT 1 FROM player WHERE player=?', (player,)).fetchone()
    observe_player(conn, grant, now)
    first = conn.execute('SELECT snapshot FROM practice_first_grant WHERE player=?', (player,)).fetchone()
    new = new or first is not None
    legacy_state = legacy.reconcile(conn, grant, now, new_player=new, initial=json.loads(first[0]) if first else None)
    if first:
        conn.execute('DELETE FROM practice_first_grant WHERE player=?', (player,))
    ensure_week(conn, grant, week, now, rules, policy)
    receive(conn, grant, now)
    pending = {r[0] for r in conn.execute('SELECT target FROM practice_pending_goal WHERE player=?', (player,))}
    settled = settle(conn, grant, now, rules, policy, recovered=pending,
                     award_since=current['evaluated_at'] if current else None, prepared=prepared)
    with phase("makina.achievements"):
        counts, unlocked, added = achievements.reconcile(conn, player, week, now, rules, legacy=new)
    new_memories = memories.reconcile(conn, player, counts, rules, new_evidence=bool(settled['confirmed']))
    grace = conn.execute('SELECT MIN(grace_end) FROM cycle WHERE player=? AND grace_end>?', (player, now)).fetchone()[0]
    remaining = conn.execute('SELECT 1 FROM practice_pending_goal WHERE player=? UNION ALL '
                             'SELECT 1 FROM practice_evidence_gap WHERE player=? LIMIT 1', (player, player)).fetchone()
    retry_scope = _archive_scope(grant) if remaining else ''
    conn.execute('INSERT INTO practice_sync_cursor VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(player) DO UPDATE SET '
                 'version=excluded.version,week=excluded.week,evaluated_at=excluded.evaluated_at,'
                 'next_grace=excluded.next_grace,delivery=excluded.delivery,counts=excluded.counts,retry_scope=excluded.retry_scope',
                 (player, version(grant), week, now, grace, _delivery_id(conn, player), encode(counts), retry_scope))
    return dict(settled=settled['confirmed'], legacy=legacy_state, achievement_counts=counts, unlocked=unlocked,
                added=added, new_memories=new_memories)


def cached(conn, player, current, page_name):
    unlocked = dict(conn.execute('SELECT achievement_id,legacy_verified FROM achievement_unlock WHERE player=?', (player,)))
    return dict(settled=0, achievement_counts=json.loads(current['counts']), unlocked=unlocked, added=[], new_memories=[],
                legacy=legacy.read(conn, player) if page_name in (None, '主页', '履历', '履历详情', '履历成就') else {})
