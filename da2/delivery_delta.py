"""Verify only missing first-delivery receipts, with paired evidence from a separate sealed batch."""

from collections import Counter
import json
from pathlib import Path
from uuid import UUID

from .db import SQL, install, transaction
from .engine import Engine, fingerprint
from .import_growth import scopes
from .relations import unique
from .runtime import run_id
from .shards import export_shard


def proof(player, number, expected, portfolio, practice):
    from taiko_bot.portfolio.acceptance import digest

    deliveries = [r for r in portfolio.tables["bot_sheet_delivery"] if r[2] == number]
    if len(deliveries) != 1:
        raise ValueError("missing receipt")
    owner, _, _, batch, actions, _, body = deliveries[0]
    data = json.loads(body, object_pairs_hook=unique)
    sent = json.loads(actions)
    if (
        owner != player
        or data["version"] != 1
        or data["player"] != player
        or data["batch"] != batch
        or data["actions"] != sent
        or not sent
        or len(sent) != len(set(sent))
        or digest(data) != expected
    ):
        raise ValueError("unverified delivery")
    confirmed = {
        r[3] for r in portfolio.tables["events"] if r[2] == batch and r[4] == "RecommendationDelivered"
    }
    if not set(sent) <= confirmed:
        raise ValueError("missing delivery event")
    watches = {chart: start for _, _, chart, start in practice.tables["watch"]}
    if any(chart not in watches or watches[chart] > data["sequence"] for chart in data["observations"]):
        raise ValueError("delivery watch conflict")
    return (
        run_id(),
        number,
        expected,
        portfolio.source_sha256,
        practice.source_sha256,
        len(sent),
        len(data["observations"]),
    )


def ingest(conn, root, portfolio, practice):
    from .delivery_check import missing
    from .check_snapshot import partition_summary

    entries, baseline = missing(conn, portfolio, practice)
    stamp, groups, seals = scopes(root)
    players = {row[0] for row in entries}
    if (
        not players
        or len(players) != len(entries)
        or groups["growth"]
        or set(groups["portfolio"]) != players
        or set(groups["practice"]) != players
        or players & baseline["practice"]
        or any(r[1] != 1 for r in entries)
    ):
        raise ValueError("unexpected receipt scope")
    install(conn, "archive", SQL / "archive.sql")
    engine = Engine(conn, "archive", "delivery-receipts", stamp, "receipt-1")
    totals = Counter()
    for player, number, digest, _ in entries:
        key = "delivery/" + digest
        try:
            pair = []
            for family in ("portfolio", "practice"):
                path = groups[family][player]
                shard = export_shard(path, family, player)
                if shard.source_sha256 != seals[path.relative_to(root).as_posix()].hex():
                    raise ValueError("file changed")
                pair.append(shard)
            row = proof(player, number, digest, *pair)
        except (KeyError, TypeError, ValueError):
            engine.block(key, "delivery_proof_mismatch")
            totals["blocked"] += 1
            continue
        status = engine.load(key, {"delivery_proof": [row]})
        totals[status] += 1
        if status == "verified":
            totals["actions"] += row[-2]
            totals["observations"] += row[-1]
    with transaction(conn, "archive", "loader") as cur:
        summary = partition_summary(cur, "archive", engine.run)
    return dict(
        snapshot=stamp,
        files=len(seals),
        summary=summary,
        counts=totals,
        passed=totals["verified"] == len(entries) == summary["verified"] == summary["partitions"],
    )


def verified(conn, delta, portfolio, practice):
    from .delivery_check import missing

    entries, _ = missing(conn, portfolio, practice)
    expected = {(number, digest): player for player, number, digest, _ in entries}
    with transaction(conn, "archive", "loader") as cur:
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        cur.execute(
            """SELECT p.partition_key,p.expected_hash,d.ledger_runtime,d.delivery,d.digest,
                 d.portfolio_hash,d.practice_hash,d.action_count,d.watch_count
            FROM archive.partition p JOIN archive.migration_run r USING(run_id)
            LEFT JOIN archive.delivery_proof d USING(run_id,partition_key)
            WHERE p.run_id=%s AND r.source_system='delivery-receipts' AND r.mapping_version='receipt-1'
            AND p.status='verified'""",
            (str(UUID(delta)),),
        )
        result = {}
        for key, checksum, *row in cur:
            runtime, number, digest = row[:3]
            if (
                runtime != run_id()
                or key != "delivery/" + digest
                or (number, digest) not in expected
                or fingerprint({"delivery_proof": [row]}) != (1, checksum)
            ):
                raise ValueError("invalid receipt proof")
            result[expected[number, digest], number] = digest
    if not result or len(result) != len(entries):
        raise ValueError("incomplete receipt proof")
    return result


if __name__ == "__main__":
    import argparse
    from .db import laboratory

    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("portfolio")
    parser.add_argument("practice")
    with laboratory() as conn:
        report = ingest(conn, **vars(parser.parse_args()))
        print(json.dumps(report))
        if not report["passed"]:
            raise SystemExit(2)
