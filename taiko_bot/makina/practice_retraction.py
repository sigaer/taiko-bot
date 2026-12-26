"""Negative evidence from a restored native chain can retire an earlier endpoint.

All receipts and paid entitlements survive. A correction withdraws the old
assertion from projections and from eligibility for *new* rewards. No edge
here can award a play or establish a new goal baseline.
"""
import json
from collections import defaultdict

from . import evidence, practice_revision


def unsteady(previous, current):
    """A documented reset, or the first return from below a known floor."""
    if not (evidence._complete_counters(current) and evidence._identified(previous)
            and evidence._child(previous, current) and evidence._same_player(previous, current)):
        return False
    # A corrected PB alone does not disprove an independently verified
    # attempt, crown or specialist goal. Their own proofs are reconciled
    # by practice_repair when the achievement is located.
    prior = previous['record'].get('stage_cnt') or 0
    return (prior < previous.get('counterFloor', {}).get('stage_cnt', 0)
            or evidence._complete_counters(previous) and current['record']['stage_cnt'] < prior)


def chain(previous, series):
    for snapshot in series:
        current = snapshot[previous['chart']]
        if not evidence._child(previous, current) or not evidence._same_player(previous, current):
            break
        yield previous, current
        previous = evidence.advance(previous, current)


def _affected(conn, player, chart, edges):
    publications = list(edges)
    for offset in range(0, len(publications), 150):
        part = publications[offset:offset + 150]
        query = ("SELECT * FROM practice_event e WHERE player=? AND chart=? AND publication IN ("
                 + ','.join('?' for _ in part) + ') AND ' + practice_revision.current() + ' ORDER BY id')
        for row in conn.execute(query, (player, chart, *part)).fetchall():
            previous, current = edges[row['publication']]
            old = json.loads(row['detail'])['current_observation']
            if old['sequence'] == current['sequence'] and evidence.same_source_chart(old, current):
                yield row, previous, current


def _retire(conn, grant, now, row, previous, current, event):
    spec = dict(json.loads(row['spec']), category='correction', behavior_category='correction')
    # The interval identifies a period to refresh, never a new attendance.
    proof = dict(previous=previous['publication'], publication=current['publication'],
                 refines=row['id'], corrected=row['kind'], attribution='counter_reset', grade='B',
                 occurred_at=None, interval_start=row['occurred_at'] or row['interval_start'],
                 interval_end=row['occurred_at'] or row['interval_end'], reward_week=None)
    if row['target_id'] is not None:
        proof['refuted_target'] = row['target_id']
    return event(conn, grant, None, 'correction', spec, proof, now, previous, current)


def disputes(conn, grant, edges):
    """Seek affected receipts, including targets that no longer need a gold watch."""
    disputed = defaultdict(dict)
    for previous, current in edges:
        if unsteady(previous, current):
            disputed[current['chart']][current['publication']] = previous, current
    return {chart: list(_affected(conn, grant.player_id, chart, pairs))
            for chart, pairs in disputed.items()}


def retract(conn, grant, now, by_chart, disputed, event):
    changed = False
    for chart, affected in disputed.items():
        issued = {t['id']: t for t in by_chart.get(chart, ())}
        for row, previous, current in affected:
            number = row['target_id']
            target = issued.get(number)
            if number is not None and target is None:
                # A second binding can disprove a physical observation of
                # this account. It cannot see, replay or complete the other
                # binding's goal. Do not put that target in by_chart.
                stored = conn.execute("SELECT legacy_id,baseline FROM practice_target WHERE player=? AND id=? "
                                      "AND status='completed'", (grant.player_id, number)).fetchone()
                if not stored or not stored['baseline']:
                    continue
                baseline = json.loads(stored['baseline'])
                receipt = json.loads(row['detail'])['current_observation']
                if not evidence._same_player(baseline, receipt):
                    continue
                target = dict(legacy_id=stored['legacy_id'])
            if not _retire(conn, grant, now, row, previous, current, event):
                continue
            changed = True
            if number is None:
                continue
            target['gold'] = False
            if row['kind'] == 'goal':
                # A grade is only meaningful in relation to a valid pass.
                later = conn.execute("SELECT * FROM practice_event e WHERE player=? AND target_id=? "
                                     "AND kind='gold' AND " + practice_revision.current(),
                                     (grant.player_id, number)).fetchall()
                for upgrade in later:
                    _retire(conn, grant, now, upgrade, previous, current, event)
                status = 'accepted' if target.get('legacy_id') is not None else 'offered'
                conn.execute("UPDATE practice_target SET status=?,completed_at=NULL,grade='',reason=? "
                             "WHERE player=? AND id=? AND status='completed'",
                             (status, '补齐记录后发现计数回退，保留原目标等待可靠进展', grant.player_id, number))
                target.update(status=status, completed_at=None, grade='')
    if changed:
        conn.execute('DELETE FROM makina_progress WHERE player=?', (grant.player_id,))
