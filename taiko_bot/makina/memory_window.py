"""When can a new observation change an existing album rank?

The Nth earliest upper bound is an upper bound on when the Nth milestone
happened, even when a tie or an interval hides the actual date. Evidence that
starts strictly later cannot change its contributors. Keep only that bound,
never the observed-at clock or a copy of the supporting plays.
"""
import json
from math import isfinite

from . import practice_revision, progress_index
from .ledger import encode


class Window:
    def __init__(self, conn, player, *, prior_counts=None):
        self.conn, self.player = conn, player
        self.progress = progress_index._cursor(conn, player)
        row = conn.execute("SELECT value FROM makina_progress WHERE player=? AND kind='account' AND name='album'",
                           (player,)).fetchone()
        self.raw = row[0] if row else None
        try:
            stored = json.loads(self.raw) if self.raw else None
            valid = (isinstance(stored, dict) and isinstance(stored.get('bounds'), dict)
                     and 'through' in stored and (stored['through'] is None or type(stored['through']) is int)
                     and all(type(v) is int or v is None for v in stored['bounds'].values()))
        except (ValueError, TypeError):
            valid = False
        self.bounds = stored['bounds'] if valid else {}
        self.through = self.progress['last_event']
        self.prior_counts = prior_counts if valid and isinstance(prior_counts, dict) else {}
        self.prior_event = stored['through'] if valid else None
        self.lower = {}
        self.repaired = not valid and self.through is not None and bool(conn.execute(
            f"SELECT 1 FROM practice_event e WHERE player=? AND {practice_revision.matches()} LIMIT 1",
            (player,)).fetchone())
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
            if self.lower.keys() - {'play', 'gold'}:
                # A dated attendance can have a separately bounded score.
                # An earlier lower bound on that score can make the first
                # gold ambiguous even if its upper bound stays identical.
                # A refinement always uses practice_revision.key's revision/
                # prefix. Avoid decompressing the observation on every play.
                extra = ("SELECT kind,detail FROM practice_event WHERE player=? AND id<=?"
                         + (" AND id>?" if stored['through'] is not None else "")
                         + " AND ((kind='goal' AND detail LIKE ?) OR event_key LIKE ?)")
                for kind, raw in conn.execute(extra, (*params, '%"gold_clock"%', 'revision/%')):
                    detail = json.loads(raw)
                    if detail.get('refines'):
                        self.repaired = True
                        self.lower[kind] = 0
                        if kind == 'correction' and detail.get('corrected'):
                            self.lower[detail['corrected']] = 0
                    clock = detail.get('gold_clock')
                    if isinstance(clock, dict):
                        lower = clock.get('occurred_at') or clock.get('interval_start') or 0
                        self.lower['gold'] = min(lower, self.lower.get('gold', lower))

    def since(self, needed):
        # Counts and album are committed in the same growth transaction.
        # The first score after years of repeats needs just the new facts.
        # Higher ranks, ambiguous absence, old writers and repairs still
        # use the original full-history adjudication.
        if all(k in ('practice', 'score', 'fc', 'df', 'specialist') and k not in self.bounds
               and self.prior_counts.get(k) == 0 for k in needed):
            return self.prior_event
        return None

    def first_window_end(self):
        """Exclusive Shanghai midnight after the earliest known practice dates.

        A search hint for long histories only. The dates cannot prove an
        achievement or narrow any of its supporting intervals.
        """
        days = self.progress['days']
        if len(days) == progress_index.DAY_LIMIT and self.progress['counts'].get('practice', 0) >= progress_index.BATCH:
            return (days[-1] + 1) * 86400 - 28800

    def rank_weeks(self, ranks):
        """Read buckets that can contribute to these ranks, including earlier delayed facts.

        The fourth direction belongs to the earliest qualifying week.
        Discovery ranks also admit facts with no attributable week.
        The normal rank calculation still adjudicates all clocks and ties.
        """
        if self.repaired or self.prior_event is None:
            return None
        rows = self.conn.execute("SELECT name,value FROM makina_progress WHERE player=? AND kind='week'",
                                 (self.player,))
        groups = {int(key): json.loads(value).get('behaviors', ()) for key, value in rows}
        explore = any(k.startswith('explore') for k in ranks)
        weeks = {w for w, kinds in groups.items() if explore and 'discovery' in kinds}
        if 'week' in ranks:
            variety = [w for w, kinds in groups.items() if len(kinds) >= 4]
            if not variety or len(variety) != self.progress['counts'].get('variety_week'):
                return None
            weeks.add(min(variety))
        if len(weeks) > 350:
            return None
        return tuple(sorted(weeks)) + ((None,) if explore else ())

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


def reference(conn, player, rules, state, *, check=False):
    """Reconstruct only the accelerator. Never edit earned pages or the economic ledger."""
    from . import memories
    ranks = dict(memories.practice_memories(conn, player, rules, memories.PRACTICE_GOALS))
    for targets, read in ((memories.GOAL_NODES, memories._goal_moments),
                          (memories.CROWN_NODES, memories._crown_moments)):
        groups = read(conn, player)
        for key, number in targets.items():
            if len(groups[key]) >= number:
                ranks[key] = memories.milestone(groups[key], number)
    if check:
        keys = memories.PRACTICE_GOALS.keys() | memories.GOAL_NODES.keys() | memories.CROWN_NODES.keys()
        recorded = {kind: (at, chart) for kind, at, chart in conn.execute(
            'SELECT kind,occurred_at,chart FROM growth_memory WHERE player=?', (player,)) if kind in keys}
        if recorded != {kind: (moment.at, moment.chart) for kind, moment in ranks.items()}:
            return None
    return encode(dict(through=state['last_event'], bounds={
        key: upper if isfinite(upper := moment.bounds()[1]) else None for key, moment in ranks.items()}))
