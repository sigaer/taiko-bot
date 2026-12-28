"""The sole Makina engine: continuous goals and independent weekly rewards."""
from contextlib import nullcontext

from taiko_bot.runtime.request_timing import measured
from . import (button_scope, collection, companion, delivery_retry, editions, features, growth_sync, memories, practice_changes, sharing,
               visits, wardrobe)
from .settlement_inputs import prepare as prepare_evidence, select_inputs
from .reward_policy import RewardPolicy
from .continuous_schema import migrate_continuous
from .continuous_views import read_model
from .economy import load_rules
from .ledger import Ledger, balances, encode, observe_player
from .legacy_snapshot import snapshot
from .notices import Notice
from .plan_state import set_preference
from .reason_codes import NoticeCode
from .reward_weeks import week_start
from .request_identity import refused


class GrowthEngine:
    def __init__(self, db_path, rules=None, *, policy=None):
        self.ledger = Ledger(db_path)
        self.rules = rules if rules is not None else load_rules()
        self.policy = policy if policy is not None else RewardPolicy()

    def rebuild(self, player):
        with self.ledger.transaction() as conn:
            return balances(conn, player)

    def repair_profile(self, grant, *, validate):
        """Restore the authorized account's cache from its immutable reward ledger."""
        validate()
        with self.ledger.transaction(recheck=validate) as conn:
            player = grant.player_id
            if not conn.execute('SELECT 1 FROM player WHERE player=?', (player,)).fetchone():
                raise ValueError('尚未建立养成档案')
            totals = balances(conn, player)
            conn.execute('INSERT INTO profile(player,exp,sand,bond) VALUES(?,?,?,?) '
                         'ON CONFLICT(player) DO UPDATE SET exp=excluded.exp,sand=excluded.sand,bond=excluded.bond',
                         (player, totals['exp'], totals['sand'], totals['bond']))
            validate()
        return totals

    def sync_sheet_delivery(self, grant, *, now):
        """Establish delivered targets. The score settlement cursor is independent."""
        grant.verify()
        with self.ledger.transaction(recheck=grant.verify) as conn:
            if not getattr(conn, "postgres", False):
                migrate_continuous(conn)
            new = not conn.execute("SELECT 1 FROM player WHERE player=?", (grant.player_id,)).fetchone()
            observe_player(conn, grant, now)
            if new:
                conn.execute('INSERT INTO practice_first_grant VALUES(?,?)',
                             (grant.player_id, encode(dict(snapshot(grant), observed_at=now))))
            growth_sync.receive(conn, grant, now)
            grant.verify()

    @measured("makina.page_model")
    def _page(self, conn, grant, now, page, page_size, page_name, state, notice, outcome='', topic=None,
              command=None):
        player = grant.player_id
        result = read_model(conn, player, week_start(now), now, notice, self.rules, page, page_size,
                            page_name=page_name, publication=grant.publication_id, grant=grant)
        inventory, equipped = collection.holdings(conn, player)
        paid = ()
        if page_name in (None, '结算', '换批结算'):
            paid = conn.execute('SELECT chart FROM weekly_reward_opportunity WHERE player=? AND slot IS NOT NULL '
                                'AND settled_publication=?', (player, grant.publication_id))
        result.update(state, settled_charts=sorted(row[0] for row in paid), inherited=[],
                      memories=memories.album(conn, player), inventory=inventory, equipped=equipped,
                      collection_outcome=outcome, theme=wardrobe.equipped(conn, player),
                      available_sand=collection.available_sand(conn, player, earned=result['profile']['sand']))
        if page_name in companion.PAGES:
            companion.attach(conn, grant, result, page_name, topic, now)
        if page_name == '主页':
            from .correspondence import unread_week
            # The fourth row must not depend on which two hints win the picture.
            result['companion']['unread'] = unread_week(conn, player, now) is not None
            result['hints'] = features.hints(conn, grant, result, now)
        module = features.owner(page_name)
        if module and command:
            result['feature'] = module.attach(conn, grant, result, command, now)
        if command and command.bot:
            result['edition'] = editions.snapshot(conn, grant, command, result, now)
        return result

    def execute(self, grant, verb='view', mission_id=None, *, now, validate, preference=None, page=1, page_size=8,
                page_name=None, request_key=None, command=None, sync_result=None):
        if verb not in ('discard', 'retain', 'view', 'settle', 'focus', 'intensity', 'quote', 'purchase', 'equip', 'unequip') and not (
                command and verb.startswith('r2.') and features.owner(page_name)):
            raise ValueError('未知养成操作')
        if verb in ('discard', 'retain') and not (command and command.edition):
            raise button_scope.StaleButton()
        if type(now) is not int or not 1 <= page_size <= 100 or page < 1:
            raise ValueError('无效的时间或页码')
        # Evidence reads inside this action share its closing fence. No page, None
        # aside, and no write leaves without a complete check of the live grant.
        with grant.fenced() if hasattr(grant, 'fenced') else nullcontext():
            return self._execute(grant, verb, mission_id, now, validate, preference, page, page_size, page_name,
                                 request_key, command, sync_result)

    def _execute(self, grant, verb, mission_id, now, validate, preference, page, page_size, page_name, request_key,
                 command, sync_result):
        week, player = week_start(now), grant.player_id
        # Static collection views can browse committed state while new score
        # evidence is pending. The first visit in a new week creates its budget.
        browse = page_name in ('试穿','商店','背包','称号','成就','成就主题','成就详情','试戴','准备卸下','回忆','回忆详情')
        plan = anchor = None
        recover = False
        with self.ledger.snapshot() as conn:
            if command and verb in ('r2.confirm', 'r2.cancel'):
                command = sharing.select_preview(conn, grant, command, now)
            current = growth_sync.cursor(conn, player) if conn is not None else None
            if current:
                ready = visits.ready(conn)
                if ready:
                    recover, duplicate = delivery_retry.status(conn, grant, request_key)
                    if duplicate and not recover:
                        return None
                if ready and not recover and verb == 'view' and not (command and command.edition) and ((browse and current['week'] == week)
                                       or not growth_sync.due(conn, grant, current, now, week)):
                    state = growth_sync.cached(conn, player, current, page_name)
                    result = self._page(conn, grant, now, page, page_size, page_name, state, Notice(), topic=preference,
                                        command=command)
                    validate()
                    return result
                if current['version'] != growth_sync.version(grant) or current['retry_scope']:
                    plan = select_inputs(conn, grant)
            if conn is not None:
                anchor = practice_changes.cursor(conn, grant)
        # Nothing was changed or shown so far. Do not start to write for a grant that is already stale.
        validate()
        prepared = prepare_evidence(grant, plan) if plan else None
        changes = practice_changes.prepare(grant, anchor, now)

        with self.ledger.transaction(recheck=validate) as conn:
            if not getattr(conn, "postgres", False):
                migrate_continuous(conn)
            if recover:
                delivery_retry.recover(conn, grant)
            if request_key and (visits.delivered(conn, player, request_key)
                                or refused(conn, request_key)
                                or command and command.conversation
                                and visits.prior_identity(conn, player, request_key, now)):
                validate()
                return None
            current = growth_sync.cursor(conn, player)
            # A writer can lose its place after a lock timeout. Never let
            # the earlier request reopen a closed week or move the cursor
            # back. Advancing its clock would also change what it authorized.
            if current and (current['week'] > week or current['evaluated_at'] > now):
                raise growth_sync.StaleEvaluation()
            if (command and command.browse and page_name in ('主页', '回信', '更多')
                    and current and current['week'] < week
                    and not growth_sync.due(conn, grant, current, now, current['week'])):
                # Monday alone can make an otherwise current page need a budget.
                # Keep the old settlement cursor so the next explicit settlement
                # still processes the week boundary and any deferred rewards.
                from .weekly_budget import ensure_week
                ensure_week(conn, grant, week, now, self.rules, self.policy)
                state = growth_sync.cached(conn, player, current, page_name)
            elif growth_sync.due(conn, grant, current, now, week):
                if command and (command.browse or command.public_preview):
                    raise button_scope.NeedsSync()
                state = growth_sync.synchronize(conn, grant, current, week, now, self.rules, self.policy,
                                                prepared=prepared, changes=changes, feedback=page_name in companion.PAGES,
                                                show_rewards=command is not None and page_name not in ('分享', '确认分享', '取消分享'))
            else:
                state = growth_sync.cached(conn, player, current, page_name)
            if command and command.edition:
                editions.consume(conn, grant, command, now)
            action = visits.changes_state(verb)
            if request_key and action and command and command.attempt and not visits.claim_action(
                    conn, player, request_key, command.attempt, now):
                validate()
                return None
            plays = state.get('new_plays', state['settled'])
            notice = Notice(NoticeCode.SETTLED, completed=plays) if verb == 'settle' or plays else Notice()
            if verb in ('focus', 'intensity'):
                set_preference(conn, player, week, verb, preference, now)
            previously_worn = memories.remember_equipped(conn, player) if verb in ('equip', 'unequip') else False
            if verb == 'r2.cancel':
                pending = sharing._pending(conn, player)
                if sharing._matches(pending, grant, command):
                    state['again'] = f"makina 分享 {pending['kind']} {pending['number'] or ''}".strip()
            if verb == 'discard':
                conn.execute('DELETE FROM purchase_quote WHERE player=?', (player,))
                outcome = 'cancelled'
            elif verb.startswith('r2.'):
                outcome = features.owner(page_name).act(conn, grant, command, now, receipt=state)
                # A letter just opened or a list just finished may open an album page of its own.
                state['new_memories'].extend(memories.nodes(conn, player, state['achievement_counts'], now, self.rules,
                                                            product_only=True))
            else:
                outcome = collection.act(conn, player, verb, mission_id, now, receipt=state)
            editions.changed(conn, player, verb, outcome, state, now)
            if outcome == 'purchased':
                state['new_memories'].extend(memories.reconcile(conn, player, state['achievement_counts'], self.rules))
            if previously_worn or (outcome == 'equipped' and memories.remember_equipped(conn, player, now)):
                state['new_memories'].append('equip')
            if sync_result is not None:
                if verb != 'settle' or not request_key:
                    raise ValueError('Missing synchronization receipt')
                facts = sync_result.record(conn, grant, request_key, state, current is None, now)
                validate()
                return facts
            page_args = (grant, now, page, page_size, page_name, state, notice, outcome, preference, command)
            # Another worker can replace a selection, quote or nickname as
            # soon as we commit. Bind the confirmation to this exact write.
            # A share is revocable. Its page rechecks the original preview
            # against the current one and can read a full period's records.
            bind_page = action and verb not in ('r2.share', 'r2.confirm')
            result = self._page(conn, *page_args) if bind_page else None
            validate()
        # Routine browsing and settlement can release the writer before
        # assembling the page. Rendering and sending always happen later.
        if result is None:
            with self.ledger.snapshot() as conn:
                result = self._page(conn, *page_args)
        return result
