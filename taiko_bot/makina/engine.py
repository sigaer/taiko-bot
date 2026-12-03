"""Atomic application entry point used under an authorized native read lease."""
from datetime import datetime, timedelta
import json
from zoneinfo import ZoneInfo

from . import achievements, candidates, collection, evidence, legacy, memories
from .economy import load_rules
from .ledger import Ledger, activity, balances, crown_state, encode, observe_player, publication
from .plan_refresh import refresh
from .plan_state import set_preference
from .replacements import exchange
from .settlement import settle_cycle
from .views import read_model
from .notices import Notice
from .reason_codes import NoticeCode, reason_code


SHANGHAI = ZoneInfo('Asia/Shanghai')


def week_start(now):
    today = datetime.fromtimestamp(now, SHANGHAI)
    monday = today.date() - timedelta(days=today.weekday())
    return int(datetime.combine(monday, datetime.min.time(), SHANGHAI).timestamp())


class GrowthEngine:
    def __init__(self, db_path, rules=None):
        self.ledger = Ledger(db_path)
        self.rules = rules if rules is not None else load_rules()

    def rebuild(self, player):
        """Reconstruct balances from immutable rows without trusting the profile cache."""
        with self.ledger.transaction() as conn:
            return balances(conn, player)

    def repair_profile(self, grant, *, validate):
        """Restore the authorized account's cache from its immutable reward ledger."""
        validate()
        with self.ledger.transaction() as conn:
            player = grant.player_id
            if not conn.execute('SELECT 1 FROM player WHERE player=?', (player,)).fetchone():
                raise ValueError('尚未建立养成档案')
            totals = balances(conn, player)
            conn.execute('INSERT INTO profile(player,exp,sand,bond) VALUES(?,?,?,?) '
                         'ON CONFLICT(player) DO UPDATE SET exp=excluded.exp,sand=excluded.sand,bond=excluded.bond',
                         (player, totals['exp'], totals['sand'], totals['bond']))
            validate()
        return totals

    def _initialize(self, conn, grant, week, now):
        player = grant.player_id
        if conn.execute('SELECT 1 FROM cycle WHERE player=? AND week=?', (player, week)).fetchone():
            return False
        frozen = encode(publication(grant))
        crowns = crown_state(conn, player)
        end = week + 7 * 86400
        grace = end + self.rules['cycle']['grace_hours'] * 3600
        conn.execute('INSERT INTO cycle(player,week,end_at,grace_end,frozen_publication,rules,'
                     'starting_crowns,original_cap) VALUES(?,?,?,?,?,?,?,?)',
                     (player, week, end, grace, frozen, encode(self.rules), encode(crowns), 0))
        activity(conn, player, week, 'CycleIssued', now, '已冻结本周计划与成长基线', grant.publication_id)
        return True

    @staticmethod
    def _mission_command(conn, grant, week, now, verb, mission_id):
        row = conn.execute('SELECT * FROM mission WHERE player=? AND week=? AND id=?',
                           (grant.player_id, week, mission_id)).fetchone()
        if row is None:
            return Notice(NoticeCode.PRACTICE_NOT_FOUND)
        if verb == 'abandon':
            if row['status'] not in ('offered', 'accepted'):
                return Notice(NoticeCode.ALREADY_ABANDONED if row['status'] == 'abandoned'
                              else NoticeCode.ALREADY_HANDLED)
            conn.execute("UPDATE mission SET status='abandoned',reason='玩家放弃' WHERE id=?", (row['id'],))
            activity(conn, grant.player_id, week, 'MissionAbandoned', now, '玩家放弃，保留原始预算',
                     grant.publication_id, row['id'])
            return Notice(NoticeCode.ABANDONED)
        if row['status'] != 'offered':
            return Notice(NoticeCode.ALREADY_HANDLED)
        spec = json.loads(row['spec'])
        unavailable = candidates.invalid_reason(spec, grant)
        if unavailable:
            return Notice(NoticeCode.CANNOT_ACCEPT, reason_code(unavailable))
        base = evidence.capture(spec, grant)
        reason = evidence.accept_reason(spec, base)
        if reason:
            return Notice(NoticeCode.CANNOT_ACCEPT, reason_code(reason))
        conn.execute("UPDATE mission SET status='accepted',accepted_at=?,baseline=?,observation=?,"
                     "reason='已建立独立基线，等待新的成绩版本' WHERE id=?",
                     (now, encode(base), encode(base), row['id']))
        activity(conn, grant.player_id, week, 'MissionAccepted', now, '已冻结接受时的独立基线',
                 grant.publication_id, row['id'])
        return Notice(NoticeCode.ACCEPTED)

    def execute(self, grant, verb='view', mission_id=None, *, now, validate, preference=None, page=1, page_size=8):
        if verb not in ('view', 'accept', 'abandon', 'settle', 'focus', 'intensity', 'replace',
                        'quote', 'purchase', 'equip', 'unequip'):
            raise ValueError('未知养成操作')
        if not isinstance(now, int) or not 1 <= page_size <= 100 or page < 1:
            raise ValueError('无效的时间或页码')
        validate()
        week = week_start(now)
        player = grant.player_id
        pool = candidates.list_candidates(grant)
        with self.ledger.transaction() as conn:
            new_player = not conn.execute('SELECT 1 FROM player WHERE player=?', (player,)).fetchone()
            observe_player(conn, grant, now)
            legacy_state = legacy.reconcile(conn, grant, now, new_player=new_player)
            initialized = self._initialize(conn, grant, week, now)
            counts, unlocked, inherited = achievements.reconcile(conn, player, week, now, self.rules, legacy=True)
            added = []
            if verb in ('focus', 'intensity'):
                set_preference(conn, player, week, verb, preference, now)
            refresh(conn, grant, week, now, pool, initial=initialized)
            notice = Notice(NoticeCode.INITIALIZED if initialized else NoticeCode.NONE)
            if verb in ('accept', 'abandon'):
                notice = self._mission_command(conn, grant, week, now, verb, mission_id)
            elif verb == 'replace':
                notice = exchange(conn, player, week, mission_id, now, pool)
            elif verb == 'settle':
                cycles = conn.execute(
                    'SELECT c.* FROM cycle c WHERE player=? AND (closed_at IS NULL OR EXISTS('
                    'SELECT 1 FROM mission m WHERE m.player=c.player AND m.week=c.week '
                    "AND m.status='expired' AND m.pending_evidence=1 AND m.baseline IS NOT NULL)) ORDER BY week", (player,)).fetchall()
                count = sum(settle_cycle(conn, player, cycle, grant, now, pool) for cycle in cycles)
                notice = Notice(NoticeCode.SETTLED, completed=count)
                counts, unlocked, added = achievements.reconcile(conn, player, week, now, self.rules, legacy=False)
            previously_worn = memories.remember_equipped(conn, player)
            outcome = collection.act(conn, player, verb, mission_id, now)
            new_memories = memories.reconcile(conn, player, counts, self.rules, new_evidence=bool(notice.completed))
            if previously_worn or (outcome == 'equipped' and memories.remember_equipped(conn, player, now)):
                new_memories.append('equip')
            result = read_model(conn, player, week, now, notice, page, page_size)
            inventory, equipped = collection.holdings(conn, player)
            result.update(legacy=legacy_state, memories=memories.album(conn, player), new_memories=new_memories,
                          achievement_counts=counts, unlocked=unlocked, inherited=inherited, added=added,
                          inventory=inventory, equipped=equipped, collection_outcome=outcome,
                          available_sand=collection.available_sand(conn, player))
            validate()  # last operation before COMMIT while native shared lease is held
        return result
