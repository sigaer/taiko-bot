"""When can a new observation change an existing album rank?

The Nth earliest upper bound is an upper bound on when the Nth milestone
happened, even when a tie or an interval hides the actual date. Evidence that
starts strictly later cannot change its contributors. Keep only that bound,
never the observed-at clock or a copy of the supporting plays.
"""
import json
from math import isfinite

from . import progress_index
from .ledger import encode


class Window:
    def __init__(self, conn, player):
        self.conn, self.player = conn, player
        self.progress = progress_index._cursor(conn, player)
        row = conn.execute("SELECT value FROM makina_progress WHERE player=? AND kind='account' AND name='album'",
                           (player,)).fetchone()
        self.raw = row[0] if row else None
        try:
            stored = json.loads(self.raw) if self.raw else None
            valid = (isinstance(stored, dict) and isinstance(stored.get('bounds'), dict)
                     and 'through' in stored and all(type(v) is int or v is None for v in stored['bounds'].values()))
        except (ValueError, TypeError):
            valid = False
        self.bounds = stored['bounds'] if valid else {}
        self.through = self.progress['last_event']
        self.lower = {}
        # The progress rebuild clears this row too. Recompute the ranks
        # once on upgrade or repair, including legacy evidence.
        if valid and self.through is not None and stored['through'] != self.through:
            query = ('SELECT kind,MIN(COALESCE(occurred_at,interval_start,0)) FROM practice_event '
                     'WHERE player=? AND id<=?')
            params = [player, self.through]
            if stored['through'] is not None:
                query += ' AND id>?'
                params.append(stored['through'])
            self.lower = dict(conn.execute(query + ' GROUP BY kind', params))

    def changed(self, key):
        if key not in self.bounds:
            return True
        from .memories import GOAL_NODES
        if key in GOAL_NODES:
            candidates = ('goal', 'gold')
        elif key in ('fc', 'fc10', 'df', 'clear'):
            candidates = ('goal', 'growth-crown')
        elif key == 'score':
            candidates = ('goal', 'growth-pb', 'growth-flag')
        elif key == 'specialist' or key.startswith('explore'):
            candidates = ('goal', 'play')
        else:
            candidates = self.lower.keys() - {'gold'}
        upper = self.bounds[key]
        return any(kind in self.lower and (upper is None or self.lower[kind] <= upper) for kind in candidates)

    def include(self, key, moment):
        upper = moment.bounds()[1]
        self.bounds[key] = upper if isfinite(upper) else None

    def save(self):
        raw = encode(dict(bounds=self.bounds, through=self.through))
        if raw != self.raw:
            self.conn.execute(progress_index.UPSERT, (self.player, 'account', 'album', raw))


def reference(conn, player, rules, state):
    """Reconstruct only the accelerator. Never edit earned pages or the economic ledger."""
    from . import memories
    ranks = dict(memories.practice_memories(conn, player, rules, memories.PRACTICE_GOALS))
    for targets, read in ((memories.GOAL_NODES, memories._goal_moments),
                          (memories.CROWN_NODES, memories._crown_moments)):
        groups = read(conn, player)
        for key, number in targets.items():
            if len(groups[key]) >= number:
                ranks[key] = memories.milestone(groups[key], number)
    return encode(dict(through=state['last_event'], bounds={
        key: upper if isfinite(upper := moment.bounds()[1]) else None for key, moment in ranks.items()}))
