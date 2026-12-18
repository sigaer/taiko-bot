"""Write probes on a fresh QA UUID, using verified historical facts."""
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
import json

from .growth_acceptance import require
from .growth_promote import promote


class _Interrupted(Exception):
    pass


def _delivery(hidden, player, stats):
    from taiko_bot.portfolio.batch import BatchStore
    from taiko_bot.portfolio.sheet_history import save

    store = BatchStore(hidden, player, makina_root=None)
    events = store.events()
    event = next(e for e in events if e['eventType'] == 'RecommendationDelivered')
    before = store.held_receipt()
    try:
        with store._transaction() as tx:
            save(tx, event['batchId'], [event['actionId']], event['timestamp'])
            raise _Interrupted
    except _Interrupted:
        pass
    require(store.held_receipt() == before, 'interrupted_delivery')
    stats['delivery_rollbacks'] += 1
    with ThreadPoolExecutor(max_workers=2) as pool:
        attempts = [pool.submit(store.deliver, event['batchId'], [event['actionId']],
                                timestamp=event['timestamp']) for _ in range(2)]
        for attempt in attempts:
            attempt.result()
    require(events == store.events(), 'delivery_duplicate')
    stats['delivery_retries'] += len(attempts)


def _watch(hidden, player, chart, sequence, stats):
    from taiko_store import PublicationStore, practice_evidence
    from .growth import practice

    store = PublicationStore(hidden, player)
    with store.shared():
        for start in (sequence, sequence+1):
            practice_evidence.enroll(store, [chart], start)
        with practice(store) as tx:
            require(tx.execute('SELECT start_sequence FROM watch WHERE chart=?', (chart,)).fetchone() ==
                    (sequence,), 'watch_watermark')
    stats['enrollment_retries'] += 2


def _award(hidden, sample, stats):
    from taiko_bot.makina.ledger import Ledger, balances
    from taiko_bot.makina.reward_weeks import WEEK
    from taiko_bot.makina.weekly_budget import ensure_week, spend, award_weeks, week_value

    ledger = Ledger(hidden/'growth.sqlite3')
    owner = sample['owner']
    player = owner['player']
    cycle, policy = sample['cycle'], sample['policy']
    rules, week = json.loads(cycle['rules']), cycle['week']
    pub = json.loads(cycle['frozen_publication'])
    grant = SimpleNamespace(player_id=player, publication_id=pub['id'], sequence=pub['sequence'],
                            fingerprint=pub['fingerprint'], source=pub['source'], lineage=pub['lineage'],
                            catalog_revision=pub['catalog'])
    # Replay only actual play observations. The claim clock advances past the
    # weekly close while the event proof and its attributed week stay unchanged.
    now = cycle['grace_end'] + 1
    with ledger.transaction() as tx:
        tx.execute('INSERT INTO player VALUES(?,?,?,?)', owner)
        tx.execute('INSERT INTO profile(player) VALUES(?)', (player,))
        tx.execute('INSERT INTO cycle VALUES(' + ','.join('?' for _ in cycle) + ')', cycle)
        for event, *_ in sample['events']:
            require(event['kind'] == 'play' and event['target_id'] is None, 'unsupported_play')
            tx.execute('INSERT INTO practice_event VALUES(' + ','.join('?' for _ in event) + ')', event)
        ensure_week(tx, grant, week+WEEK, now, rules, policy)

    def replay(tx, duplicate):
        for event, behaviors, growth, slot in sample['events']:
            grant.publication_id = event['publication']
            outcome = spend(tx, grant, event, now, rules, policy, behaviors)
            if duplicate:
                require(outcome is None, 'duplicate_payment')
            else:
                require(outcome == dict(week=week, chart=event['chart'], growth=growth, credited=slot is not None),
                        'late_claim')
        award_weeks(tx, grant, now, rules, changed=[week])

    try:
        with ledger.transaction() as tx:
            replay(tx, False)
            raise _Interrupted
    except _Interrupted:
        pass
    with ledger.snapshot() as tx:
        require(not tx.execute('SELECT 1 FROM reward LIMIT 1').fetchone() and
                not tx.execute('SELECT 1 FROM weekly_reward_opportunity LIMIT 1').fetchone(), 'reward_rollback')
    stats['reward_rollbacks'] += 1
    with ledger.transaction() as tx:
        replay(tx, False)
        paid = tx.execute('SELECT * FROM reward ORDER BY id').fetchall()
        total = balances(tx, player)
        require(paid and all(row['week'] == week for row in paid), 'claim_week')
        require(week_value(tx, player, week)[1] == sample['used'] and
                week_value(tx, player, week+WEEK)[1] == 0, 'week_budget')
    def duplicate():
        with ledger.transaction() as tx:
            replay(tx, True)
            require(balances(tx, player) == total and
                    tx.execute('SELECT * FROM reward ORDER BY id').fetchall() == paid, 'reward_replay')

    with ThreadPoolExecutor(max_workers=2) as pool:
        attempts = [pool.submit(duplicate) for _ in range(2)]
        for attempt in attempts:
            attempt.result()
    from taiko_bot.makina.plan_state import set_preference
    from taiko_bot.portfolio.practice_preferences import saved
    with ledger.transaction() as tx:
        set_preference(tx, player, week, 'focus', '成绩', now)
        set_preference(tx, player, week, 'focus', '成绩', now)
        require(tx.execute("SELECT count(*) FROM activity WHERE kind='PreferencesUpdated'").fetchone()
                == (1,), 'duplicate_preference')
    require(saved(hidden, player)['focus'] == '成绩', 'preference_readback')
    stats['saved_preferences'] += 1
    stats['late_claims'] += len(sample['events'])
    stats['reward_retries'] += len(attempts) * len(sample['events'])
    stats['late_rewards'] += len(paid)


def trial(conn, hidden, family, source, sample, stats):
    if family == 'growth':
        return _award(hidden, sample, stats)
    player, value = sample
    if family == 'practice':
        # The isolated run has no live source yet. Practice RLS requires one
        # before importing watches, even when the evidence is already verified.
        from taiko_store import PublicationStore

        with PublicationStore(hidden, player).exclusive() as store:
            require(store.reader().publication is None, 'nonempty_probe_source')
            store.commit({'current': b'{"profile":{},"songs":[]}'})
    receipt = promote(conn, family, source, player)
    require(not receipt['resumed'], 'nonempty_probe_scope')
    if family == 'portfolio':
        _delivery(hidden, player, stats)
    else:
        _watch(hidden, player, *value, stats)


def trade_trial(conn, hidden, source, stats):
    """Select from actual spendable balances in a separate full ledger copy."""
    from taiko_bot.makina import collection
    from taiko_bot.makina.collection_catalog import TITLES
    from taiko_bot.makina.ledger import Ledger
    from .growth_ledger import promote_ledger

    receipt = promote_ledger(conn, source)
    require(not receipt['resumed'], 'purchase_copy_not_fresh')
    ledger = Ledger(hidden/'growth.sqlite3')
    offers = sorted((t for t in TITLES if t.price and t.price > 0), key=lambda t: (t.price, t.number))
    selected = None
    with ledger.snapshot() as tx:
        for (player,) in tx.execute('SELECT player FROM player ORDER BY player'):
            inventory, _ = collection.holdings(tx, player)
            before = collection.available_sand(tx, player)
            title = next((t for t in offers if t.price <= before and t.id not in inventory), None)
            if title:
                stats['eligible_buyers'] += 1
                if selected is None:
                    selected = player, title, inventory, before
        if not selected:
            stats['purchase_skipped_no_eligible_buyer'] += 1
            return
        player, title, inventory, before = selected
        now = tx.execute('SELECT floor(extract(epoch FROM clock_timestamp()))::bigint').fetchone()[0]
        previous = tx.execute('SELECT count(*) FROM purchase WHERE player=?', (player,)).fetchone()[0]
        profile = tx.execute('SELECT * FROM profile WHERE player=?', (player,)).fetchone()
    with ledger.transaction() as tx:
        require(collection.act(tx, player, 'quote', title.number, now) == 'confirm', 'purchase_quote')
    try:
        with ledger.transaction() as tx:
            require(collection.act(tx, player, 'purchase', title.number, now) == 'purchased', 'purchase_attempt')
            raise _Interrupted
    except _Interrupted:
        pass
    with ledger.snapshot() as tx:
        require(not collection.owned(tx, player, title) and collection.available_sand(tx, player) == before,
                'purchase_rollback')
        stats['purchase_rollbacks'] += 1

    def purchase():
        with ledger.transaction() as tx:
            return collection.act(tx, player, 'purchase', title.number, now)

    with ThreadPoolExecutor(max_workers=2) as pool:
        attempts = [pool.submit(purchase) for _ in range(2)]
        require(sorted(x.result() for x in attempts) == ['owned', 'purchased'], 'purchase_concurrency')
    require(purchase() == 'owned', 'purchase_retry')
    with ledger.transaction() as tx:
        require(collection.act(tx, player, 'equip', title.number, now) == 'equipped', 'purchase_equip')
    with ledger.snapshot() as tx:
        items, equipped = collection.holdings(tx, player)
        require(items == dict(inventory, **{title.id: now}) and equipped == title.id, 'purchase_entitlement')
        require(tx.execute('SELECT count(*) FROM purchase WHERE player=?', (player,)).fetchone() == (previous+1,),
                'purchase_count')
        require(collection.available_sand(tx, player) == before-title.price, 'purchase_price')
        require(tx.execute('SELECT * FROM profile WHERE player=?', (player,)).fetchone() == profile,
                'earned_balance_changed')
    stats['nonzero_purchases'] += 1
    stats['purchase_duplicate_rejections'] += 2
    stats['equipped_entitlements'] += 1
