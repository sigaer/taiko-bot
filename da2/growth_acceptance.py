"""Read-only acceptance checks over frozen application projections."""
from contextlib import contextmanager
from hashlib import sha256
import json

from taiko_bot.portfolio.acceptance import digest

from .db import transaction
from .engine import fingerprint
from .growth_ledger import KEY, OPTIONAL_TABLES, TABLES


class Mismatch(ValueError):
    """Only static validation codes may go into the public report."""


def require(value, code):
    if not value:
        raise Mismatch(code)


@contextmanager
def stage(errors, name):
    try:
        yield
    except Mismatch as error:
        errors[name + '.' + str(error)] += 1
    except Exception as error:
        # PostgreSQL exceptions, paths and counterexamples may contain source data.
        errors[name + '.' + type(error).__name__] += 1


def check_batches(hidden, player, stats, deliveries, probes):
    from taiko_bot.portfolio.batch import BatchStore
    from taiko_bot.portfolio.batch_storage import _pool
    from taiko_bot.portfolio.outcome_metrics import metrics
    from taiko_bot.portfolio.presentation import project_bot, project_viewer
    from taiko_bot.portfolio.publication_state import head

    store = BatchStore(hidden, player, makina_root=None)
    if not store.exists():
        stats['without_batches'] += 1
        return False
    events = store.events()
    require(all(e['playerId'] == player for e in events), 'event_scope')
    feedback = metrics(events)
    for name in ('deliveredActions', 'attemptedActions', 'openActions', 'completedActions',
                 'attemptUnknownActions', 'pbImprovements'):
        stats[name] += feedback[name]
    stats['events'] += len(events)
    sent = {(e['batchId'], e['actionId']) for e in events if e['eventType'] == 'RecommendationDelivered'}
    require(len(sent) == feedback['deliveredActions'], 'duplicate_exposure')
    assigned = set()
    with store._transaction(read=True) as db:
        checkpoint = head(db)
        for row in db.execute('SELECT * FROM batches ORDER BY rowid'):
            material, state = json.loads(row['material']), json.loads(row['state'])
            pool = _pool(material)
            if 'displayIds' not in state:
                store._choose_display(pool, state)
                stats['legacy_display_upgrade'] += 1
            by_id = {card['actionId']: card for card in pool}
            shown = state['displayIds']
            require(len(shown) == len(set(shown)) and set(shown) <= set(state['assignedIds'])
                    and not set(shown).intersection(state['invalidated']), 'frozen_assignments')
            assigned.update((row['id'], action) for action in state['assignedIds'])
            batch = dict(batchId=row['id'], displayActions=[by_id[k] for k in shown],
                         displayLimits=state.get('displayLimits', {}))
            bot, viewer = project_bot(batch), project_viewer(batch)
            require(set(bot.action_ids) <= set(shown) and set(viewer.action_ids) <= set(shown), 'card_scope')
            stats['bot_cards'] += len(bot.action_ids)
            stats['viewer_cards'] += len(viewer.action_ids)
            stats['batches'] += 1
            latest = row
        require(sent <= assigned, 'unassigned_delivery')
        for batch_id, actions in db.execute('SELECT batch,actions FROM bot_sheet_delivery'):
            require(all((batch_id, action) in sent for action in json.loads(actions)), 'delivery_events')
            stats['acknowledged_sheets'] += 1
    held, receipt = store.held_sheet(), store.held_receipt()
    if receipt:
        require(held['batchId'] == receipt['batch'] and
                [a['actionId'] for a in held['displayActions']] == json.loads(receipt['actions']), 'held_sheet')
        stats['held_cards'] += len(project_bot(held).action_ids)
    for delivery in store.growth_deliveries():
        context = json.loads(delivery['growth'])
        require(context['player'] == player and context['batch'] == delivery['batch'] and
                context['actions'] == json.loads(delivery['actions']), 'delivery_growth')
        deliveries[player, delivery['id']] = digest(context)
        stats['growth_receipts'] += 1
    expected = checkpoint or latest
    require(store.cursor() == (expected['sequence'], expected['snapshot']), 'publication_cursor')
    eligible = {card['chart_id'] for card in pool}
    current = store.current_bot_display(latest['snapshot'], latest['fingerprint'], eligible)
    visible = store.current_display(latest['snapshot'], latest['fingerprint'], eligible, sequence=latest['sequence'])
    if checkpoint:
        require(current is None and visible is None, 'stale_display_visible')
        stats['pending_publications'] += 1
    else:
        require(current == bot and visible.action_ids == viewer.action_ids, 'current_display')
        stats['current_displays'] += 1
    if sent and ('portfolio' not in probes or (not checkpoint and not probes['portfolio'][1])):
        probes['portfolio'] = player, not checkpoint
    return True


def check_evidence(hidden, identity, stats, probes):
    from taiko_store import PublicationStore, practice_evidence
    from .growth import practice

    store = PublicationStore(hidden, identity)
    with store.shared(), practice(store) as tx:
        watches = dict(tx.execute('SELECT chart,start_sequence FROM watch'))
        stats['watches'] += len(watches)
        if watches:
            probes.setdefault('practice', (identity, next(iter(watches.items()))))
        previous = None
        covered = 0
        for commit, seq, raw, meta, checksum in tx.execute('SELECT * FROM receipt ORDER BY sequence'):
            require(sha256((raw+'\n'+meta).encode()).hexdigest() == checksum, 'receipt_hash')
            manifest = json.loads(raw)
            require(manifest['identity'] == identity and manifest['sequence'] == seq
                    and manifest['commitId'] == commit, 'receipt_owner')
            parent = manifest.get('previousCommitId')
            if previous:
                if previous[0] == seq-1:
                    require(parent == previous[1], 'receipt_parent')
                else:
                    stats['noncontiguous_intervals'] += 1
            previous = seq, commit
            charts, rows = set(), {}
            for chart, data, checksum in tx.execute('SELECT chart,rows,checksum FROM chart WHERE publication=?', (commit,)):
                require(sha256(data.encode()).hexdigest() == checksum, 'chart_hash')
                require(chart in watches and watches[chart] <= seq, 'chart_before_watch')
                charts.add(chart)
                for index, value in json.loads(data):
                    require(index not in rows or rows[index] == value, 'chart_row_conflict')
                    require(chart in practice_evidence._row_charts(value), 'chart_row_scope')
                    rows[index] = value
            replay = practice_evidence.read(store, seq-1, parent, seq, charts)
            require(replay == ((manifest, dict(_meta=json.loads(meta), songs=[rows[i] for i in sorted(rows)])),),
                    'evidence_replay')
            stats['receipt_replays'] += 1
            stats['replayed_scores'] += len(rows)
            covered += len(charts)
        require(covered == tx.execute('SELECT count(*) FROM chart').fetchone()[0], 'orphan_charts')
        stats['charts'] += covered


def _profile(tx, player, stats):
    from taiko_bot.makina import collection
    from taiko_bot.makina.ledger import balances
    from taiko_bot.makina.continuous_views import read_model
    from taiko_bot.makina.continuous_targets import rows
    from taiko_bot.makina.notices import Notice

    totals = balances(tx, player)
    profile = tx.execute('SELECT exp,sand,bond FROM profile WHERE player=?', (player,)).fetchone()
    require(profile and dict(profile) == totals, 'reward_totals')
    require(collection.available_sand(tx, player) >= 0, 'negative_balance')
    inventory, equipped = collection.holdings(tx, player)
    require(not equipped or equipped in inventory, 'equipment')
    purchases = {r[0] for r in tx.execute('SELECT item_id FROM purchase WHERE player=?', (player,))}
    require(purchases <= inventory.keys(), 'purchase_entitlement')
    stats['owned_items'] += len(inventory)
    stats['purchased_items'] += len(purchases)
    targets = rows(tx, player)
    for target in targets:
        stats['target_' + target['status']] += 1
    stats['targets'] += len(targets)
    cycle = tx.execute('SELECT c.week,c.rules FROM cycle c JOIN weekly_reward_budget b USING(player,week) '
                       'WHERE c.player=? ORDER BY c.week DESC LIMIT 1', (player,)).fetchone()
    if cycle:
        week, rules = cycle
        model = read_model(tx, player, week, week, Notice(), json.loads(rules), 1, 32)
        require({k: model['profile'][k] for k in totals} == totals, 'display_balance')
        require([(row['id'], row['status']) for row in model['missions']] ==
                [(row['id'], row['status']) for row in targets], 'display_goals')
        stats['growth_pages'] += 1
        stats['weekly_rewards'] += model['rewards_total']
    else:
        stats['without_weekly_budget'] += 1
    stats['profiles'] += 1


def _weeks(tx, stats, probes):
    from taiko_bot.makina.reward_weeks import interval_week, week_start
    from taiko_bot.makina.weekly_budget import week_value

    for event in tx.execute("SELECT * FROM practice_event WHERE kind='play'"):
        stamp = event['occurred_at']
        week = week_start(stamp) if stamp is not None else interval_week(event['interval_start'], event['interval_end'])
        require(event['reward_week'] == week, 'reward_clock')
        stats['play_events'] += 1
        if week is None:
            stats['ambiguous_week'] += 1
        elif week_start(event['observed_at']) != week:
            stats['cross_week_observations'] += 1
    for budget in tx.execute('SELECT * FROM weekly_reward_budget ORDER BY week'):
        player, week = budget['player'], budget['week']
        policy, used, growth = week_value(tx, player, week)
        require(0 <= used <= policy.opportunities and 0 <= growth <= policy.growth_cap, 'budget')
        slots = tx.execute('SELECT w.*,e.player AS owner,e.reward_week,e.chart AS event_chart,'
                           'r.player AS payee,r.week AS paid_week,r.raw FROM weekly_reward_opportunity w '
                           'LEFT JOIN practice_event e ON e.id=w.event_id LEFT JOIN reward r ON r.id=w.reward_id '
                           'WHERE w.player=? AND w.week=? ORDER BY w.slot', (player, week)).fetchall()
        require([s['slot'] for s in slots if s['slot'] is not None] == list(range(1, used+1)), 'slot_order')
        for slot in slots:
            if slot['event_id'] is not None:
                require((slot['owner'], slot['reward_week'], slot['event_chart']) ==
                        (player, week, slot['chart']), 'opportunity_attribution')
                if slot['slot'] is not None:
                    require((slot['payee'], slot['paid_week'], slot['raw']) ==
                            (player, week, slot['growth']), 'opportunity_reward')
            else:
                require(slot['legacy_reward'] is not None, 'missing_opportunity_source')
        stats['opportunities'] += len(slots)
        stats['budgets'] += 1
        if used and not budget['legacy_growth'] and all(s['event_id'] is not None for s in slots):
            if used > probes.get('growth', {}).get('used', 0):
                events = []
                for s in slots:
                    event = tx.execute('SELECT * FROM practice_event WHERE id=?', (s['event_id'],)).fetchone()
                    events.append((event, json.loads(s['behaviors']), s['growth'], s['slot']))
                cycle = tx.execute('SELECT * FROM cycle WHERE player=? AND week=?', (player, week)).fetchone()
                original = tx.execute('SELECT * FROM player WHERE player=?', (player,)).fetchone()
                probes['growth'] = dict(events=events, cycle=cycle, owner=original, policy=policy, used=used)


def check_ledger(conn, hidden, source, stats, errors, probes, deliveries):
    from taiko_bot.makina.ledger import Ledger

    with transaction(conn, 'growth', 'loader') as cur:
        cur.execute('SET TRANSACTION READ ONLY')
        cur.execute("SELECT status FROM growth.partition WHERE run_id=%s AND partition_key=%s", (source, KEY))
        require(cur.fetchone() == ('verified',), 'unverified_source')
        cur.execute("SELECT original_bytes FROM growth.ledger_row WHERE run_id=%s AND partition_key=%s "
                    "AND relation_name='manifest' AND ordinal=0", (source, KEY))
        columns = json.loads(bytes(cur.fetchone()[0]))['columns']
        tables = tuple(name for name in TABLES if name not in OPTIONAL_TABLES or name in columns)
    with Ledger(hidden/'growth.sqlite3').snapshot() as tx:
        receipt = tx.execute('SELECT source_run::text,partition_key,rows,projected_hash FROM ledger_source').fetchone()
        require(receipt and receipt[:2] == (source, KEY), 'ledger_source')

        def table_rows(name):
            with tx.cursor.connection.cursor(name='qa_ledger') as reader:
                reader.itersize = 256
                reader.execute(f'SELECT * FROM growth.{name}')
                for row in reader:
                    yield row[:-1]

        actual = fingerprint({name: table_rows(name) for name in tables})
        require(actual == receipt[2:], 'ledger_projection')
        stats['verified_rows'] = actual[0]
        stats['verified_tables'] = len(tables)
        stats['rewards'] = tx.execute('SELECT count(*) FROM reward').fetchone()[0]
        stats['legacy_missions'] = tx.execute('SELECT count(*) FROM mission').fetchone()[0]
        if deliveries is not None:
            for owner, delivery, checksum in tx.execute('SELECT player,delivery,digest FROM practice_delivery_sync'):
                if deliveries.get((owner, delivery)) != checksum:
                    errors['growth.delivery_reference'] += 1
                else:
                    stats['matched_deliveries'] += 1
        for player, in tx.execute('SELECT player FROM player'):
            with stage(errors, 'growth.profile'):
                _profile(tx, player, stats)
        _weeks(tx, stats, probes)
