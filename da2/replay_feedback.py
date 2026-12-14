"""Logical replay of archived events in original order through the application writer."""

from collections import Counter
import json
import os
from pathlib import Path
from uuid import UUID
from .check_growth import _inventory, _independent
from .db import laboratory
from .growth_acceptance import require, stage
from .ops.deny_legacy import guard


class ProbeRollback(Exception):
    pass


def replay(conn, source):
    from taiko_bot.portfolio.batch import BatchStore
    from taiko_bot.portfolio.batch_storage import _record
    from taiko_bot.portfolio.outcome_metrics import metrics

    errors, stats, kinds = Counter(), Counter(), Counter()
    hidden = Path(os.environ["DA2_TEST_SOCKET"]) / "unmounted-events"
    require(not hidden.exists(), "legacy_visible")
    scopes = _inventory(conn, "portfolio", str(UUID(source)), stats)
    for key, status, player, _, _ in scopes:
        with stage(errors, "events"):
            require(status == "verified" and player, "bad_partition")
            store = BatchStore(hidden, player, makina_root=None)
            with store._transaction(read=True) as tx:
                receipt = tx.execute(
                    "SELECT source_run::text,partition_key FROM live_shard_source"
                ).fetchone()
                require(receipt and tuple(receipt) == (source, key), "wrong_source")
                events = []
                for batch, action, kind, origin, body in tx.execute(
                    "SELECT batch,action,type,source,body FROM events ORDER BY rowid"
                ):
                    item = json.loads(body)
                    require(
                        (batch, action, kind, origin, player)
                        == tuple(
                            item[k] for k in ("batchId", "actionId", "eventType", "sourceId", "playerId")
                        ),
                        "event_key",
                    )
                    events.append(item)
                batches = {r[0] for r in tx.execute("SELECT id FROM batches")}
                require(all(event["batchId"] in batches for event in events), "orphan_event")
            if not events:
                stats["empty_streams"] += 1
                continue
            with _independent(conn, {"portfolio"}):
                try:
                    with store._transaction() as tx:
                        for _ in range(2):
                            for event in events:
                                _record(tx, event)
                            actual = [
                                json.loads(r[0]) for r in tx.execute("SELECT body FROM events ORDER BY rowid")
                            ]
                            require(
                                actual == events and metrics(actual) == metrics(events), "feedback_mismatch"
                            )
                        raise ProbeRollback
                except ProbeRollback:
                    with store._transaction(read=True) as tx:
                        require(
                            tx.execute("SELECT count(*) FROM events").fetchone()[0] == 0, "events_survived"
                        )
                stats["rollbacks"] += 1
            stats["events"] += len(events)
            stats["retries"] += len(events)
            kinds.update(item["eventType"] for item in events)
    return dict(source=source, stats=stats, errors=errors, kinds=kinds)


if __name__ == "__main__":
    import sys

    attempts = guard()
    with laboratory() as c:
        result = replay(c, sys.argv[1])
    result.update(denied_attempts=attempts, passed=not attempts and not result["errors"])
    print(json.dumps(result, sort_keys=True))
    if not result["passed"]:
        raise SystemExit(2)
