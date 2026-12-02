"""Atomic application entry point used under an authorized native read lease."""
from datetime import datetime, timedelta
import json
from zoneinfo import ZoneInfo

from . import candidates, evidence
from .economy import evaluate_week, load_rules
from .ledger import Ledger, activity, balances, crown_state, encode, observe_player, publication
from .planning import select, task
from .settlement import settle_cycle
from .views import read_model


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
        issued = select(self.rules, candidates.list_candidates(grant), crowns)
        valuation = evaluate_week(self.rules, [task(spec) for spec in issued], [], crowns.copy())
        end = week + 7 * 86400
        grace = end + self.rules['cycle']['grace_hours'] * 3600
        conn.execute('INSERT INTO cycle(player,week,end_at,grace_end,frozen_publication,rules,'
                     'starting_crowns,original_cap) VALUES(?,?,?,?,?,?,?,?)',
                     (player, week, end, grace, frozen, encode(self.rules), encode(crowns), valuation['raw_cap']))
        conn.executemany("INSERT INTO mission(player,week,spec,status) VALUES(?,?,?,'offered')",
                         [(player, week, encode(spec)) for spec in issued])
        activity(conn, player, week, 'CycleIssued', now, '已冻结本周计划与成长基线', grant.publication_id)
        return True

    @staticmethod
    def _mission_command(conn, grant, week, now, verb, mission_id):
        row = conn.execute('SELECT * FROM mission WHERE player=? AND week=? AND id=?',
                           (grant.player_id, week, mission_id)).fetchone()
        if row is None:
            return '当前账号的本周计划里没有这项任务。'
        if verb == 'abandon':
            if row['status'] not in ('offered', 'accepted'):
                return '任务状态已更新，无需再次放弃。'
            conn.execute("UPDATE mission SET status='abandoned',reason='玩家放弃' WHERE id=?", (row['id'],))
            activity(conn, grant.player_id, week, 'MissionAbandoned', now, '玩家放弃，保留原始预算',
                     grant.publication_id, row['id'])
            return '已放弃，本周预算保留。'
        if row['status'] != 'offered':
            return '这项任务已经处理过了。'
        spec = json.loads(row['spec'])
        unavailable = candidates.invalid_reason(spec, grant)
        if unavailable:
            return f'暂时无法接受：{unavailable}。请核对本周结算。'
        base = evidence.capture(spec, grant)
        reason = evidence.accept_reason(spec, base)
        if reason:
            return f'暂时无法接受：{reason}。'
        conn.execute("UPDATE mission SET status='accepted',accepted_at=?,baseline=?,observation=?,"
                     "reason='已建立独立基线，等待新的成绩版本' WHERE id=?",
                     (now, encode(base), encode(base), row['id']))
        activity(conn, grant.player_id, week, 'MissionAccepted', now, '已冻结接受时的独立基线',
                 grant.publication_id, row['id'])
        return '约好了！已记录当前基线，之后的有效变化才能完成任务。'

    def execute(self, grant, verb='view', mission_id=None, *, now, validate, page=1, page_size=8):
        if verb not in ('view', 'accept', 'abandon', 'settle', 'refresh'):
            raise ValueError('未知养成操作')
        if not isinstance(now, int) or not 1 <= page_size <= 100 or page < 1:
            raise ValueError('无效的时间或页码')
        validate()
        week = week_start(now)
        player = grant.player_id
        with self.ledger.transaction() as conn:
            observe_player(conn, grant, now)
            initialized = self._initialize(conn, grant, week, now)
            notice = '真希奈记下了本周的起点。' if initialized else ''
            if verb in ('accept', 'abandon'):
                notice = self._mission_command(conn, grant, week, now, verb, mission_id)
            elif verb == 'refresh':
                from .plan_refresh import refresh
                notice = refresh(conn, grant, week, now, candidates.list_candidates(grant))
            elif verb == 'settle':
                pool = candidates.list_candidates(grant)
                cycles = conn.execute(
                    'SELECT c.* FROM cycle c WHERE player=? AND (closed_at IS NULL OR EXISTS('
                    'SELECT 1 FROM mission m WHERE m.player=c.player AND m.week=c.week '
                    "AND m.status='expired' AND m.pending_evidence=1 AND m.baseline IS NOT NULL)) ORDER BY week", (player,)).fetchall()
                count = sum(settle_cycle(conn, player, cycle, grant, now, pool) for cycle in cycles)
                notice = f'已核对可验证的成绩变化，本次完成 {count} 项。'
            result = read_model(conn, player, week, now, notice, page, page_size)
            validate()  # last operation before COMMIT while native shared lease is held
        return result
