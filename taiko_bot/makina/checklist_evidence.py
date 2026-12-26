"""Recheck attendance, achievement and score changes on their own clocks after a list edit."""
import json

from . import practice_revision
from .shared_experience_evidence import verify
from .shared_experience_query import _FACTS, _ids, _initial_passes

# Do not replay years of improvements for a list the player kept open.
# A longer history is reported as a lower bound.
GAIN_LIMIT = 12


class Found:
    def __init__(self):
        self.proven, self.unsure, self.older = [], [], []
        self.gains = []
        self.gold = False

    def outcome(self, row):
        """Only a verified pass (not the account's target status) can close a goal on this binding."""
        if self.gold:
            return 'gold'
        if any(f.kind == 'goal' for f in self.proven):
            return 'reached'
        if any(f.kind in ('goal', 'gold') for f in self.unsure + self.older):
            return 'earlier'
        if self.proven:
            return 'played' if row['target_id'] and row['role'] != 'warmup' else 'done'
        return 'unsure' if self.unsure else ''

    def progress(self):
        """Count only confirmed PB intervals, excluding gaps and overlaps after corrections."""
        amount, floor = 0, 0
        for before, after in sorted(self.gains):
            amount += max(0, after - max(before, floor))
            floor = max(floor, after)
        plays = [f for f in self.proven if f.kind == 'play']
        unchanged = None
        if plays and not amount:
            before = plays[0].previous['record'].get('high_score')
            after = plays[-1].current['record'].get('high_score')
            if before and before == after:
                unchanged = before
        return dict(gain=amount, limited=len(self.gains) > GAIN_LIMIT, unchanged=unchanged)

    def note(self, row, event, fact):
        since = row['added_at']
        if fact.kind == 'growth-pb':
            # The query already checked the PB's own clock. verify() also
            # applies the previous counter floor on a score-only rollback.
            self.gains.append((fact.previous['record']['high_score'], fact.current['record']['high_score']))
            return
        if fact.target_id is not None and fact.target_id != row['target_id']:
            return
        # A direct pass can also be gold. That grade sometimes has a
        # wider interval than the ordinary pass in the same receipt.
        if fact.gold and (fact.occurred_at or fact.interval_start or 0) >= since:
            self.gold = True
        last = event['occurred_at'] or event['interval_end']
        first = event['interval_start']
        if event['occurred_at'] and (fact.kind == 'play' or json.loads(event['detail']).get('delta') == 1):
            first = event['occurred_at']
        if last is not None and last < since:
            self.older.append(fact)
        elif first is not None and first >= since:
            self.proven.append(fact)
        else:
            self.unsure.append(fact)


def read(conn, grant, rows, now, *, detail=False):
    """Probe only the latest and proven play endpoints, the goal and a bounded set of PB receipts.

    Replaying a delayed score is not evidence of having played since the list edit.
    Older list rows may have no stored id cursor, so both clocks still matter.
    """
    if not rows:
        return {}
    found = {row['chart']: Found() for row in rows}
    listed = {row['chart']: row for row in rows}
    player = grant.player_id
    probes, args = [], [player]
    for row in rows:
        since = row['added_at']
        # Otherwise two plays from another valid platform can hide both
        # endpoints of this binding's own verified play in between.
        # Stop on an unscoped legacy row and let verify() reject it,
        # without walking the entire history for an absent field.
        params = (player, row['chart'], row['cursor'], since, grant.binding_observation)
        query = ("SELECT id FROM practice_event p WHERE player=? AND chart=? AND kind='{}' "
                 "AND id>? AND observed_at>? AND "
                 "COALESCE(json_extract(detail,'$.current_observation.binding'),'') IN ('',?) AND "
                 + practice_revision.current('p'))
        probes.append('SELECT id FROM (' + query.format('play') + ' ORDER BY id DESC LIMIT 1) latest')
        args.extend(params)
        proven = query + ' AND COALESCE(occurred_at,interval_start)>=?'
        for order in (('ASC', 'DESC') if detail else ('DESC',)):
            probes.append('SELECT id FROM (' + proven.format('play') + f' ORDER BY id {order} LIMIT 1) proven')
            args.extend((*params, since))
        if detail:
            probes.append('SELECT id FROM (' + proven.format('growth-pb') +
                          f' ORDER BY id DESC LIMIT {GAIN_LIMIT + 1}) improvements')
            args.extend((*params, since))
        if row['target_id']:
            probes.append("SELECT id FROM practice_event WHERE player=? AND target_id=? AND kind IN ('goal','gold') AND id>?")
            args.extend((player, row['target_id'], row['cursor']))
    query = _FACTS + _ids(conn, ' UNION ALL '.join(probes)) + ' ORDER BY e.id'
    events = conn.execute(query, args).fetchall()
    first = _initial_passes(conn, events, grant, now)
    for event in events:
        row = listed.get(event['chart'])
        if not row or event['observed_at'] <= row['added_at']:
            continue
        fact = verify(event, conn=conn, grant=grant, now=now, initial=first.get(event['initial_id']))
        if fact:
            found[event['chart']].note(row, event, fact)
    return found
