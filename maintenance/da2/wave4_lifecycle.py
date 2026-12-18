"""Resume internal publication delivery from the committed Inbox, never resend external effects."""

from uuid import NAMESPACE_URL, uuid5
import os
from da2 import events, runtime
from wave4_probe import check, RUN
from wave4_business import PLAYER, BATCH, SONGS, ROOT, PLAY, CLAIM, ACTOR, engine, reader

AGG = "score/" + RUN + "/" + PLAYER
TICK = str(uuid5(NAMESPACE_URL, AGG + "/settlement"))
BODY = (AGG + "/" + str(CLAIM)).encode()


def operations(aggregate):
    with runtime.session("score", readonly=True) as cur:
        cur.execute(
            "SELECT operation_id::text FROM score.outbox WHERE aggregate_id=%s ORDER BY sequence",
            (aggregate,),
        )
        result = [r[0] for r in cur]
        check(len(result) == 3)
        return result


def relay(case):
    player = PLAYER if case != "reconcile" else "94000044001"
    aggregate = "score/" + RUN + "/" + player
    items = operations(aggregate)
    if case == "interrupt":
        check(events.transfer_publication(items[0]))
        print("worker interrupt after durable Inbox and before producer confirmation", flush=True)
        os._exit(75)
    for index, op in enumerate(items):
        applied = events.transfer_publication(op)
        if case == "redeliver" or (case == "resume" and index == 0):
            check(not applied)
        events.acknowledge_publication(op)
    from taiko_bot.portfolio.publications import catch_up
    from taiko_bot.portfolio.batch import BatchStore

    batch = BatchStore(BATCH, player)
    before = batch.events()
    catch_up(BATCH, ROOT, SONGS, player)
    check(batch.cursor()[0] == 3)
    if case == "redeliver":
        check(before == batch.events())
    with runtime.session("portfolio") as cur:
        cur.execute(
            """UPDATE portfolio.outbox SET status='delivered' WHERE aggregate_id=%s
              AND kind='portfolio.observe' AND operation_id::text=ANY(%s) AND status='pending'""",
            (aggregate, items),
        )
        if case == "redeliver":
            check(cur.rowcount == 0)
        cur.execute(
            """SELECT count(*) FROM portfolio.inbox i JOIN portfolio.outbox o
            USING(aggregate_id,operation_id,sequence,digest) WHERE i.producer='score'
            AND i.aggregate_id=%s AND o.status='delivered'""",
            (aggregate,),
        )
        check(cur.fetchone() == (3,))
    if case == "redeliver":
        try:
            with runtime.session("portfolio") as cur:
                events.accept(cur, "portfolio", "score", items[0], aggregate, 1, b"altered")
        except ValueError as e:
            check(str(e) == "event conflict")
        else:
            raise ValueError("modified replay accepted")
        print("conflicting Inbox replay rejected")
    print("worker", case, "receipts 3 tasks 3 cursor 3 events", len(batch.events()))


def schedule():
    for attempt in range(2):
        with runtime.session("control") as cur:
            created = events.enqueue(cur, "control", TICK, AGG, 1, "growth.settle", 1, str(CLAIM), BODY)
            if attempt:
                check(not created)
    print("timer committed one logical settlement task")


def progress():
    with runtime.session("control") as cur:
        cur.execute(
            "SELECT status,digest,kind,effect_ref FROM control.outbox WHERE operation_id=%s FOR UPDATE",
            (TICK,),
        )
        row = cur.fetchone()
        from hashlib import sha256

        check(row[1:] == (sha256(BODY).hexdigest(), "growth.settle", str(CLAIM)))
        if row[0] == "pending":
            check(events.claim(cur, "control", TICK))
    from taiko_bot.makina.reward_weeks import week_start

    growth = engine()
    previous = None
    for i in range(2):
        with reader().grant(ACTOR) as grant:
            result = growth.execute(grant, now=CLAIM, validate=grant.verify)
        print("settled", result["settled"])
        if i:
            check(result["settled"] == 0)
        with growth.ledger.snapshot() as tx:
            rows = tx.execute(
                "SELECT id,week,exp,sand,bond FROM reward WHERE player=? ORDER BY id", (PLAYER,)
            ).fetchall()
            print("reward rows", len(rows), "sand", sum(r[3] for r in rows))
            check(rows and all(r[1] == week_start(PLAY) for r in rows))
            if i:
                check(previous == rows)
            previous = rows
    with runtime.session("growth") as cur:
        events.accept(cur, "growth", "control", TICK, AGG, 1, BODY)
    with runtime.session("control") as cur:
        cur.execute(
            "UPDATE control.outbox SET status='delivered' WHERE operation_id=%s AND status IN ('unknown','delivered')",
            (TICK,),
        )
        check(cur.rowcount == 1)
    print("cross-week claim matched play week; immutable reward replay")


def buy():
    from taiko_bot.makina import collection
    from taiko_bot.makina.collection_catalog import TITLES

    ledger = engine().ledger
    with ledger.snapshot() as tx:
        before = collection.available_sand(tx, PLAYER)
        offers = sorted(
            (t for t in TITLES if t.price and t.price > 0 and not collection.owned(tx, PLAYER, t)),
            key=lambda t: t.price,
        )
        print("available", before, "minimum offer", offers[0].price)
        title = offers[0]
    from taiko_bot.makina.ledger import credit
    from taiko_bot.makina.reward_weeks import week_start
    from taiko_bot.makina.economy import load_rules

    rules = load_rules()
    check(before == 10 and title.price == 60)
    with ledger.transaction() as tx:
        check(collection.act(tx, PLAYER, "quote", title.number, CLAIM + 1) == "insufficient")
        for _ in range(2):
            credit(
                tx,
                PLAYER,
                {"week": week_start(PLAY)},
                rules,
                "wave4_fixture",
                "wave4/checkout",
                CLAIM,
                "Wave4 isolated checkout fixture",
                "wave4/checkout",
                sand=50,
            )
    with ledger.transaction() as tx:
        before = collection.available_sand(tx, PLAYER)
        check(before == 60)
        print("insufficient rejected, QA-only checkout funding 50, available", before)
        check(collection.act(tx, PLAYER, "quote", title.number, CLAIM + 1) == "confirm")
    for expected in ("purchased", "owned"):
        with ledger.transaction() as tx:
            check(collection.act(tx, PLAYER, "purchase", title.number, CLAIM + 2) == expected)
    with ledger.snapshot() as tx:
        check(
            collection.available_sand(tx, PLAYER) == before - title.price
            and collection.owned(tx, PLAYER, title)
        )
    print("purchase committed and replayed, exact debit", title.price)


def ledger_check():
    from da2.growth import ledger
    from taiko_bot.makina import collection
    from taiko_bot.makina.reward_weeks import week_start

    with ledger(readonly=True) as tx:
        rows = tx.execute("SELECT week,sand FROM reward WHERE player=?", (PLAYER,)).fetchall()
        check(rows and all(r[0] == week_start(PLAY) for r in rows))
        purchases = tx.execute("SELECT item_id,price FROM purchase WHERE player=?", (PLAYER,)).fetchall()
        check(len(purchases) == 1)
        check(collection.available_sand(tx, PLAYER) == sum(r[1] for r in rows) - purchases[0][1])
        check(purchases[0][0] in collection.holdings(tx, PLAYER)[0])
    print("fresh process verified rewards, debit and ownership")


def execute_step(case):
    if case in ("resume", "interrupt", "redeliver", "reconcile"):
        return relay(case)
    if case == "settle":
        return schedule()
    if case == "progress":
        return progress()
    if case == "buy":
        return buy()
    if case in ("ledger-check", "cold-timer"):
        return ledger_check()
    if case == "cold-worker":
        return relay("redeliver")
    if case == "cold-sync":
        from wave4_business import score

        return score(True)
    raise ValueError("unsupported case")
