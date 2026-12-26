"""Integrity and bounded reads for the account's derived practice sets."""
import json

from taiko_bot.portfolio.acceptance import digest
from . import goal_rewards
from .ledger import encode

WRITE_BATCH = 150


class Incomplete(ValueError):
    """The affected projection must be rebuilt before it can support any new award."""


class PlayPrefix:
    """Rule out absent play pairs during one ordered replay, never infer a match.

    Only a scan from the first event sees the complete prefix. A collision
    costs an extra indexed lookup. No hash or slot survives the replay.
    """

    def __init__(self):
        self._slots = bytearray(256 * 1024)

    def _bit(self, key):
        offset = hash(key) % (8 * len(self._slots))
        return offset // 8, 1 << (offset % 8)

    def add(self, key):
        slot, mask = self._bit(key)
        self._slots[slot] |= mask

    def may_contain(self, key):
        slot, mask = self._bit(key)
        return bool(self._slots[slot] & mask)


def pack(player, kind, name, value):
    # A partial JSON object can still parse and silently drop a watch or
    # a previously counted direction. This is a consistency check only.
    return encode(dict(value, check=digest([player, kind, name, value])[:16]))


def unpack(player, kind, name, raw):
    try:
        value = json.loads(raw)
        check = value.pop('check', None) if isinstance(value, dict) else None
        if check and check == digest([player, kind, name, value])[:16]:
            return value
    except (TypeError, ValueError, RecursionError):
        pass
    raise Incomplete


class Buckets:
    """Only touched player/chart and player/week sets are loaded and written."""
    def __init__(self, conn, player, previous):
        self.conn, self.player, self.previous = conn, player, previous
        self.known, self.original = {}, {}

    def _prior(self, kind, names):
        """New key or missing row? Seek only these names *before* the current batch.

        Small explicit IN lists use the player/chart and player/week indexes
        even under PG row policies with heavily skewed history.
        """
        state, conn, player = self.previous, self.conn, self.player
        keys = names if kind == 'chart' else [int(name) for name in names]
        if kind == 'gold':
            return state['counts'].get('gold_pass') and any(f['gold'] for f in goal_rewards.facts(
                conn, player, targets=keys, through=state['last_event']))
        marks = '(' + ','.join('?' for _ in keys) + ')'
        field = 'chart' if kind == 'chart' else 'reward_week'
        if state['last_event'] is not None and conn.execute(
                f'SELECT 1 FROM practice_event WHERE player=? AND id<=? AND {field} IN {marks} LIMIT 1',
                (player, state['last_event'], *keys)).fetchone():
            return True
        if kind == 'week' and state['last_reward'] is not None and conn.execute(
                f'SELECT 1 FROM reward WHERE player=? AND id<=? AND tier IN (4,5) AND week IN {marks} LIMIT 1',
                (player, state['last_reward'], *keys)).fetchone():
            return True
        if state['legacy'] is None:
            return False
        # Verified old missions predate continuous practice. They can own
        # this key even when there is no practice_event on the chart.
        if kind == 'week':
            query = f'SELECT 1 FROM evidence_event WHERE player=? AND achieved=1 AND week IN {marks} LIMIT 1'
            return conn.execute(query, (player, *keys)).fetchone()
        return conn.execute('SELECT 1 FROM mission m JOIN evidence_event e '
                            'ON (m.player,m.week,m.id)=(e.player,e.week,e.mission_id) '
                            f"WHERE e.player=? AND e.achieved=1 AND json_extract(spec,'$.chart') IN {marks} LIMIT 1",
                            (player, *keys)).fetchone()

    def load(self, kind, names):
        remaining = sorted({str(k) for k in names if (kind, str(k)) not in self.known})
        for name in remaining:
            self.known[kind, name] = {}
        if self.previous is None:
            return
        for start in range(0, len(remaining), 350):
            batch = remaining[start:start+350]
            for key, raw in self.conn.execute(
                    'SELECT name,value FROM makina_progress WHERE player=? AND kind=? AND name IN ('
                    + ','.join('?' for _ in batch) + ')', (self.player, kind, *batch)):
                self.known[kind, key] = unpack(self.player, kind, key, raw)
                self.original[kind, key] = raw
        missing = [name for name in remaining if (kind, name) not in self.original]
        for start in range(0, len(missing), 100):
            if self._prior(kind, missing[start:start+100]):
                raise Incomplete

    def __call__(self, kind, name):
        return self.known.setdefault((kind, str(name)), {})

    def save(self, upsert_for):
        # Each (kind, name) occurs once. Send bounded batches in the caller's
        # transaction, staying below even SQLite's old 999-parameter limit.
        values = []
        for (kind, name), value in self.known.items():
            if value and (raw := pack(self.player, kind, name, value)) != self.original.get((kind, name)):
                values.extend((self.player, kind, name, raw))
                if len(values) == 4 * WRITE_BATCH:
                    self.conn.execute(upsert_for(WRITE_BATCH), values)
                    values = []
        if values:
            self.conn.execute(upsert_for(len(values) // 4), values)
