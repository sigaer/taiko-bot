"""Legacy snapshots and permanent titles, with no Journey event or reward writes."""
from dataclasses import asdict
import json

from .legacy_catalog import MILESTONES, RULE_VERSION
from .legacy_history import recover
from .legacy_snapshot import snapshot
from .ledger import encode


def comparable(baseline, latest):
    # No difference is presented even for comparable lower bounds. This flag
    # only informs the reader when source/catalog/coverage has changed.
    return all(encode(baseline.get(key)) == encode(latest.get(key))
               for key in ('source', 'lineage', 'catalog_revision', 'coverage', 'issues', 'observed_courses'))


def _grant_milestones(conn, player, current, now, source):
    if not current.get('authoritative'):
        return 0
    added = 0
    for milestone in MILESTONES:
        value = current['metrics'][milestone.metric]
        status = current['coverage'][milestone.metric]
        if status not in ('complete', 'lower_bound') or type(value) is not int or value < milestone.threshold:
            continue
        inserted = conn.execute('INSERT INTO legacy_milestone VALUES(?,?,?,?,?,?,?,?) '
                                'ON CONFLICT(player,milestone_id) DO NOTHING',
                                (player, milestone.id, now, RULE_VERSION, current['publication'],
                                 current['fingerprint'], value, source)).rowcount
        added += inserted
        if inserted and milestone.item_id:
            conn.execute('INSERT INTO inventory_entitlement VALUES(?,?,?,?) '
                         'ON CONFLICT(player,item_id) DO NOTHING',
                         (player, milestone.item_id, now, f'legacy_milestone/{milestone.id}'))
    return added


def reconcile(conn, grant, now, *, new_player, initial=None):
    """Called after observe_player, before the existing final grant validation."""
    player = grant.player_id
    row = conn.execute('SELECT * FROM legacy_profile WHERE player=?', (player,)).fetchone()
    added = 0
    if row is None:
        latest = dict(snapshot(grant), observed_at=now)
        first = conn.execute('SELECT first_publication FROM player WHERE player=?', (player,)).fetchone()[0]
        try:
            anchor = json.loads(first)
        except (ValueError, TypeError):
            anchor = None
        baseline = (initial or latest) if new_player else recover(grant, anchor)
        kind = ('first_makina_observation' if new_player else
                'makina_first_publication' if baseline is not None else 'r1_3_adoption')
        # Historical achievement time is deliberately absent. This is the
        # time R1.3 established this archive, including restored snapshots.
        baseline_at = initial['observed_at'] if initial else now
        baseline = dict(baseline if baseline is not None else latest, observed_at=baseline_at)
        conn.execute('INSERT INTO legacy_profile VALUES(?,?,?,?,?,?)',
                     (player, kind, baseline_at, encode(baseline), encode(latest), RULE_VERSION))
        added += _grant_milestones(conn, player, baseline, now, 'legacy_baseline')
        added += _grant_milestones(conn, player, latest, now, 'legacy_baseline')
    else:
        baseline, latest = json.loads(row['baseline']), json.loads(row['latest'])
        kind, baseline_at = row['baseline_kind'], row['baseline_at']
        # Catalog/source changes can change the normalized projection without
        # changing the immutable score object. Revalidate and label that scope.
        identity = (grant.publication_id, grant.fingerprint, grant.source, grant.catalog_revision)
        previous = tuple(latest[key] for key in ('publication', 'fingerprint', 'source', 'catalog_revision'))
        if identity != previous:
            latest = dict(snapshot(grant), observed_at=now)
            conn.execute('UPDATE legacy_profile SET latest=?,rule_version=? WHERE player=?',
                         (encode(latest), RULE_VERSION, player))
            added += _grant_milestones(conn, player, latest, now, 'legacy_observation')
    return _projection(conn, player, kind, baseline_at, baseline, latest, added, row is None)


def read(conn, player):
    row = conn.execute('SELECT * FROM legacy_profile WHERE player=?', (player,)).fetchone()
    return _projection(conn, player, row['baseline_kind'], row['baseline_at'],
                       json.loads(row['baseline']), json.loads(row['latest']), 0, False)


def _projection(conn, player, kind, baseline_at, baseline, latest, added, adopted):
    unlocked = {r[0] for r in conn.execute('SELECT milestone_id FROM legacy_milestone WHERE player=?', (player,))}
    milestones = [dict(asdict(m), unlocked=m.id in unlocked,
                       value=latest['metrics'][m.metric], coverage=latest['coverage'][m.metric]) for m in MILESTONES]
    # Return the same JSON-shaped aggregate on first observation and re-open.
    # Native lineage/course tuples otherwise become lists only after restart.
    return dict(baseline_kind=kind, baseline_at=baseline_at,
                baseline=json.loads(encode(baseline)), latest=json.loads(encode(latest)),
                comparable=comparable(baseline, latest), milestones=milestones,
                new_milestones=added, adopted=adopted)
