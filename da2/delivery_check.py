"""Reconcile immutable delivery hashes across independently captured shards. No account auto-linking."""

from collections import Counter
from datetime import datetime, timezone, timedelta
import json
from uuid import UUID

from .runtime import session, run_id


def receipts():
    with session("growth", readonly=True) as cur:
        cur.execute(
            "SELECT player,delivery,digest,at FROM growth.practice_delivery_sync WHERE run_id=%s", (run_id(),)
        )
        return list(cur)


def missing(conn, portfolio, practice):
    from .db import transaction

    approved = {}
    for family, source, domain in (("portfolio", portfolio, "portfolio"), ("practice", practice, "score")):
        with transaction(conn, domain, "loader") as cur:
            cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            cur.execute(
                f"""SELECT scope_key FROM {domain}.shard JOIN {domain}.partition USING(run_id,partition_key)
                  WHERE run_id=%s AND status='verified'""",
                (str(UUID(source)),),
            )
            approved[family] = {k for (k,) in cur}
            if not approved[family]:
                raise ValueError("missing baseline")
    extra = [r for r in receipts() if r[0] not in approved["portfolio"]]
    return extra, approved


def check(conn, portfolio, practice, *, delta=None):
    from .check_growth import _inventory
    from .growth import portfolio as store
    from taiko_bot.portfolio.acceptance import digest

    extra, approved = missing(conn, portfolio, practice)
    base = approved["portfolio"]
    outside = {r[0] for r in extra}
    if delta:
        rows = _inventory(conn, "portfolio", str(UUID(delta)), Counter())
        added = {r[2] for r in rows if r[1] == "verified"}
        if not added <= outside or len(added) != len(rows):
            raise ValueError("unrelated delta")
    else:
        added = set()
    expected = {(a, b): d for a, b, d, _ in receipts()}
    observed = {}
    for player in sorted(base | added):
        with store(player, readonly=True) as db:
            for i, body in db.execute("SELECT id,growth FROM bot_sheet_delivery WHERE growth IS NOT NULL"):
                data = json.loads(body)
                if data["player"] != player:
                    raise ValueError("delivery scope")
                observed[player, i] = digest(data)
    stats = Counter()
    for key, checksum in expected.items():
        if key[0] not in base | added:
            stats["outside_scope"] += 1
        elif key not in observed:
            stats["missing_receipt"] += 1
        elif observed[key] != checksum:
            stats["hash_mismatch"] += 1
        elif key[0] in base:
            stats["base_matched"] += 1
        else:
            stats["delta_matched"] += 1
    stats["unmatched_portfolio"] = len(observed.keys() - expected.keys())
    zone = timezone(timedelta(hours=8))
    times = [datetime.fromtimestamp(row[3], zone).isoformat() for row in extra]
    return dict(
        runtime=run_id(),
        portfolio=portfolio,
        practice=practice,
        delta=delta,
        baseline_excluded_players=len(outside),
        outside_practice=len(outside - approved["practice"]),
        first=min(times, default=None),
        last=max(times, default=None),
        ledger_receipts=len(expected),
        counts=dict(stats),
        passed=stats["base_matched"] + stats["delta_matched"] == len(expected)
        and not stats["unmatched_portfolio"],
    )


if __name__ == "__main__":
    from .db import laboratory
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("portfolio")
    parser.add_argument("practice")
    parser.add_argument("--delta")
    with laboratory() as conn:
        report = check(conn, **vars(parser.parse_args()))
        print(json.dumps(report))
        if not report["passed"]:
            raise SystemExit(2)
