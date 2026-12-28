"""A bounded display receipt. Rewards, observations and settlement remain owned by GrowthEngine."""
from dataclasses import dataclass
import json

from taiko_bot.portfolio.acceptance import digest
from . import growth_sync, visits
from .ledger import encode
from .native import NativeReadError
from .request_identity import interrupted, refused

PREFIX = 'sync.result.'
TTL = 86400
PENDING = 'sync.pending.'


def _charts(data):
    # Count changed counters and personal bests only for unambiguous rows.
    rows = {}
    for song in data['songs']:
        key = (song.get('song_no', song.get('song_id')), song.get('level'))
        if None in key or song.get('side', 'single') not in (None, 'single'):
            continue
        counters = tuple(song.get(field) for field in ('stage_cnt', 'high_score', 'best_score_rank',
                         'clear_cnt', 'full_combo_cnt', 'dondaful_combo_cnt'))
        rows[key] = None if key in rows or song.get('_duplicate_chart') else counters
    return rows


def _scope(owner, command):
    return digest([command.bot, command.conversation, owner.player_id, owner.source,
                   owner.observation, owner.revision])


def remember_failed(ledger, owner, command, request, now):
    """The request digest identifies the exact failed delivery, never a new write target."""
    with ledger.transaction(receipt=True) as conn:
        conn.execute('INSERT INTO makina_setting(player,name,value,updated_at) VALUES(?,?,?,?) '
                     'ON CONFLICT(player,name) DO UPDATE SET value=excluded.value,updated_at=excluded.updated_at',
                     (owner.player_id, PENDING + _scope(owner, command), request, now))


def pending(ledger, owner, command, now):
    with ledger.snapshot() as conn:
        if not conn or not visits.ready(conn):
            return None
        row = conn.execute('SELECT value FROM makina_setting WHERE player=? AND name=? AND updated_at BETWEEN ? AND ?',
                           (owner.player_id, PENDING + _scope(owner, command), now - TTL, now)).fetchone()
        if row and not visits.delivered(conn, owner.player_id, row[0]):
            return row[0]


def dismiss(ledger, owner, command, request):
    with ledger.transaction(receipt=True) as conn:
        conn.execute('DELETE FROM makina_setting WHERE player=? AND name=? AND value=?',
                     (owner.player_id, PENDING + _scope(owner, command), request))


def read_result(ledger, owner, command, request, now):
    """Only a confirmed settlement from this sender, binding version and chat may be re-sent."""
    with ledger.snapshot() as conn:
        if not conn or refused(conn, request):
            return None, ''
        if not visits.ready(conn):
            return None, interrupted(conn, request, now)
        if (visits.delivered(conn, owner.player_id, request)
                or visits.prior_identity(conn, owner.player_id, request, now)):
            return None, ''
        row = conn.execute('SELECT value FROM makina_setting WHERE player=? AND name=? AND updated_at BETWEEN ? AND ?',
                           (owner.player_id, PREFIX + digest(request), now - TTL, now)).fetchone()
        if row:
            result = json.loads(row[0])
            if result['scope'] == _scope(owner, command):
                return result, ''
            return None, ''
        return None, interrupted(conn, request, now)


@dataclass
class Update:
    owner: object
    command: object
    publication: dict | None = None
    changed: int = 0
    improved: int = 0
    baseline: bool = False
    public_fallback: bool = False
    promotion: dict | None = None

    def capture(self, store, previous, current):
        """Called by the authenticated owner under its write lease. Commit success is checked separately."""
        self.publication = store.reader().publication
        self.baseline = previous is None
        if not self.baseline:
            old, new = _charts(previous), _charts(current)
            for key, record in new.items():
                if not record or key in old and not old[key]:
                    continue
                if key not in old or old[key] != record:
                    self.changed += 1
                    if (key in old and type(record[1]) is int and type(old[key][1]) is int
                            and record[1] > old[key][1]):
                        self.improved += 1

    def verify(self, grant):
        owner = self.owner
        if ((owner.player_id, owner.source, owner.observation, owner.revision) !=
                (grant.player_id, grant.source, grant.binding_observation, grant.binding_revision)
                or grant.lineage != (owner.source, owner.player_id, ())):
            raise NativeReadError('changed')
        if self.publication != dict(commitId=grant.publication_id, sequence=grant.sequence):
            raise NativeReadError('unavailable')
        grant.verify()

    def record(self, conn, grant, request, state, first, now):
        """Same transaction as the existing score cursor. No later read can change this card."""
        self.verify(grant)
        player = grant.player_id
        cursor = growth_sync.cursor(conn, player)
        credits = state.get('credits') or {}
        independent = 0
        if credits.get('growth'):
            rows = conn.execute(
                'SELECT o.growth,e.spec FROM weekly_reward_opportunity o JOIN practice_event e '
                'ON e.id=o.event_id AND e.player=o.player WHERE o.player=? AND o.reward_id BETWEEN ? AND ?',
                (player, *credits['ids']))
            independent = sum(value for value, spec in rows if json.loads(spec).get('origin') == 'self')
        facts = dict(scope=_scope(self.owner, self.command), publication=digest(self.publication),
                     baseline=self.baseline, first=first, source=grant.source, changed=self.changed,
                     improved=self.improved, public=self.public_fallback, promotion=self.promotion,
                     plays=len(state.get('fresh_plays', ())), multiple=bool(state.get('multiple_plays')),
                     pending=bool(cursor['retry_scope'] or grant.ambiguous_charts), independent=independent,
                     late=bool(credits.get('late')),
                     **{key: credits.get(key, 0) for key in ('growth', 'exp', 'sand', 'bond')})
        conn.execute('DELETE FROM makina_setting WHERE player=? AND name LIKE ? AND updated_at<?',
                     (player, 'sync.%', now - TTL))
        conn.execute('INSERT INTO makina_setting(player,name,value,updated_at) VALUES(?,?,?,?)',
                     (player, PREFIX + digest(request), encode(facts), now))
        return facts
