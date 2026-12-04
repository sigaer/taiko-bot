"""Review candidate: goal lifetime, evidence lifetime and weekly budget are independent."""
from . import achievements, candidates, collection, legacy, memories
from .continuous_policy import CandidatePolicy
from .continuous_schema import migrate_continuous
from .continuous_targets import adopt, synchronize, command
from .continuous_settlement import settle
from .continuous_views import read_model
from .economy import load_rules
from .ledger import Ledger, balances, observe_player
from .notices import Notice
from .plan_state import set_preference
from .reason_codes import NoticeCode
from .reward_weeks import week_start
from .weekly_budget import ensure_week


class ContinuousGrowthEngine:
    def __init__(self, db_path, rules=None, *, policy=None):
        self.ledger = Ledger(db_path)
        self.rules = rules if rules is not None else load_rules()
        self.policy = policy if policy is not None else CandidatePolicy()

    def rebuild(self, player):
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

    def execute(self, grant, verb='view', mission_id=None, *, now, validate, preference=None, page=1, page_size=8):
        if verb not in ('view', 'accept', 'abandon', 'settle', 'focus', 'intensity', 'replace',
                        'quote', 'purchase', 'equip', 'unequip'):
            raise ValueError('未知养成操作')
        if type(now) is not int or not 1 <= page_size <= 100 or page < 1:
            raise ValueError('无效的时间或页码')
        validate()
        week, player = week_start(now), grant.player_id
        pool = candidates.list_candidates(grant)
        with self.ledger.transaction() as conn:
            migrate_continuous(conn)
            new = not conn.execute('SELECT 1 FROM player WHERE player=?', (player,)).fetchone()
            observe_player(conn, grant, now)
            legacy_state = legacy.reconcile(conn, grant, now, new_player=new)
            ensure_week(conn, grant, week, now, self.rules, self.policy)
            adopt(conn, grant, now)
            # Settle outgoing observations before adding freshly displayed goals.
            settled = settle(conn, grant, now, self.rules, self.policy)
            synchronize(conn, grant, pool, now)
            notice = Notice(NoticeCode.SETTLED, completed=settled['confirmed']) if verb == 'settle' or settled['confirmed'] else Notice()
            if verb in ('focus', 'intensity'):
                set_preference(conn, player, week, verb, preference, now)
            if verb in ('accept', 'abandon', 'replace'):
                notice = command(conn, grant, verb, mission_id, now)
            counts, unlocked, added = achievements.reconcile(conn, player, week, now, self.rules, legacy=new)
            previously_worn = memories.remember_equipped(conn, player)
            outcome = collection.act(conn, player, verb, mission_id, now)
            new_memories = memories.reconcile(conn, player, counts, self.rules, new_evidence=bool(settled['confirmed']))
            if previously_worn or (outcome == 'equipped' and memories.remember_equipped(conn, player, now)):
                new_memories.append('equip')
            result = read_model(conn, player, week, now, notice, self.rules, page, page_size)
            inventory, equipped = collection.holdings(conn, player)
            paid = conn.execute('SELECT chart FROM weekly_reward_opportunity WHERE player=? AND slot IS NOT NULL '
                                'AND settled_publication=?', (player, grant.publication_id))
            result.update(settled=settled['confirmed'], settled_charts=sorted(row[0] for row in paid),
                legacy=legacy_state, memories=memories.album(conn, player), new_memories=new_memories,
                achievement_counts=counts, unlocked=unlocked, inherited=[], added=added,
                inventory=inventory, equipped=equipped, collection_outcome=outcome,
                available_sand=collection.available_sand(conn, player))
            validate()
        return result
