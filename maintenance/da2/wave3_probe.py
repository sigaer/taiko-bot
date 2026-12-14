"""Read real Wave 3 inputs from isolated application units. Aggregate output only."""

import argparse
from collections import Counter
import os
from pathlib import Path
import pwd
import sys
import traceback

BASE = Path("/opt/taiko-da2/wave3-1214")
HIDDEN = Path("/nonexistent/da2")
PORTFOLIO = Path("/home/sigaer/.taiko-owner-review/BOT-R2.2/段位样式/状态")


def check(ok):
    if not ok:
        raise ValueError("controlled acceptance failed")


def read_scores():
    from da2 import runtime
    from taiko_store import PublicationStore
    from taiko_bot.runtime.player.center.score_calculator import compute_all_from_userdata_records

    with runtime.session("score", readonly=True) as cur:
        cur.execute("""SELECT DISTINCT ON (s.kind) s.source_id FROM score.source s
          JOIN score.observation o USING(run_id,partition_key,source_id)
          WHERE s.source_id ~ '^[0-9]{1,25}$' AND o.ordinal=0 ORDER BY s.kind,o.mtime_ns DESC""")
        ids = cur.fetchall()
    check(len(ids) == 2)
    for (sid,) in ids:
        store = PublicationStore(HIDDEN, sid)
        with store.shared():
            doc = store.repository.current_document()
        ratings = compute_all_from_userdata_records(doc["songs"])
        check(len(ratings) > 0)
        print("current and rating", len(doc["songs"]), len(ratings))


def generate_recommendations():
    """No BatchStore query, delivery or acknowledgement. Recompute from an enrolled head."""
    from da2 import growth, runtime
    from taiko_store import PublicationStore
    from taiko_bot.portfolio import policy
    from taiko_bot.portfolio.acceptance import digest
    from taiko_bot.portfolio.public_materials import PublicMaterials
    from taiko_bot.portfolio.worker import execute

    players = list(growth.enrolled())
    with runtime.session("score", readonly=True) as cur:
        cur.execute(
            """SELECT h.source_id,h.commit_id,o.mtime_ns FROM score.head h
           JOIN score.observation o USING(run_id,partition_key,source_id)
           WHERE o.ordinal=0 AND h.source_id=ANY(%s) ORDER BY o.mtime_ns DESC,h.source_id LIMIT 1""",
            (players,),
        )
        player, head, observed = cur.fetchone()
    store = PublicationStore(HIDDEN, player)
    with store.shared():
        check(store.view()["commitId"] == head)
        current = store.repository.current_document()
    version = policy.selected()
    check(version == policy.R3)
    request = dict(
        root=str(PORTFOLIO),
        songs=str(HIDDEN / "songs"),
        player=player,
        publication=head,
        fingerprint=digest(current),
        current=current,
        observed_at=observed / 1e9,
        policy=version,
    )
    with PublicMaterials().activate():
        result = execute(request)
    check(
        result["candidatePool"] and result["catalogRevision"] and result["modelVersions"]["policy"] == version
    )
    with store.shared():
        check(store.view()["commitId"] == head)
    print("generated from managed head", version, "candidates", len(result["candidatePool"]), "no delivery")


def worker():
    from da2 import growth, models
    from da2.growth_acceptance import check_batches, check_evidence, _profile, _weeks
    from taiko_bot.portfolio.catalog_material import load_material
    from taiko_bot.portfolio.inputs import read
    from da2.runtime import session
    from taiko_bot.makina.ledger import Ledger

    print("model", models.active_growth())
    _, charts, rhythm = load_material(PORTFOLIO, HIDDEN, read(PORTFOLIO / "inputs/catalog.json"))
    print("index", len(charts), "rhythm", len(rhythm))
    check(charts and rhythm)
    totals, deliveries, probes = Counter(), {}, {}
    players = growth.enrolled()
    for player in players:
        check_batches(HIDDEN, player, totals, deliveries, probes)
    print("recommendation", len(players), dict(totals))
    check(totals["events"] == 5866)
    with session("score", readonly=True) as cur:
        cur.execute("SELECT source_id FROM score.source")
        ids = [r[0] for r in cur]
    totals = Counter()
    for sid in ids:
        with session("score", readonly=True) as cur:
            cur.execute("SELECT set_config('taiko.scope_key',%s,true)", (sid,))
            cur.execute("SELECT 1 FROM score.live_shard_source LIMIT 1")
            has_evidence = bool(cur.fetchone())
        if has_evidence:
            check_evidence(HIDDEN, sid, totals, probes)
            totals["sources"] += 1
    print("practice", dict(totals))
    check(
        (totals["sources"], totals["receipt_replays"], totals["charts"], totals["watches"])
        == (110, 142, 4888, 2285)
    )
    totals = Counter()
    with Ledger(HIDDEN / "growth.sqlite3").snapshot() as tx:
        for (player,) in tx.execute("SELECT player FROM player"):
            _profile(tx, player, totals)
            totals["players"] += 1
        _weeks(tx, totals, probes)
        for owner, delivery, digest in tx.execute(
            "SELECT player,delivery,digest FROM practice_delivery_sync"
        ):
            check(deliveries.get((owner, delivery)) == digest)
            totals["matched"] += 1
    print("makina", dict(totals))
    check(totals["matched"] == 204)


def sync():
    from da2.runtime import session
    from da2.control import targets
    from da2.runtime_score import _require_live_run
    from taiko_store.publication import PublicationError
    from da2.runtime import run_id
    from da2.ops.production import rollback_score
    from taiko_store import PublicationStore
    from uuid import uuid4

    check([t.kind for t in targets()] == ["local"])
    with session("score", readonly=True) as cur:
        cur.execute("SELECT DISTINCT ON(kind) kind,source_id FROM score.source ORDER BY kind,source_id")
        ids = dict(cur)
        _require_live_run(cur, run_id(), ids["managed"])
        try:
            _require_live_run(cur, run_id(), ids["current_only"])
        except PublicationError:
            print("sync local selection and source fence")
        else:
            raise ValueError("unsealed writer")
    store = PublicationStore(HIDDEN, ids["managed"])
    with store.shared():
        original = store.view()
        raw = store.read_object(original["files"]["current"])
    nonce = uuid4().hex
    with rollback_score(), store.exclusive():
        first = store.commit({"current": raw}, transaction_id=nonce)
        again = store.commit({"current": raw}, transaction_id=nonce)
        check(
            first["commitId"] == again["commitId"] == nonce and first["sequence"] == original["sequence"] + 1
        )
        store.repository.cursor.execute("SELECT count(*) FROM score.outbox WHERE effect_ref=%s", (nonce,))
        check(store.repository.cursor.fetchone() == (1,))
    with store.shared():
        check(store.view() == original)
        store.repository.cursor.execute("SELECT count(*) FROM score.outbox WHERE effect_ref=%s", (nonce,))
        check(store.repository.cursor.fetchone() == (0,))
    print("publication exact bytes, nonce replay and rollback verified")


def main():
    p = argparse.ArgumentParser(allow_abbrev=False)
    p.add_argument("--scope", required=True, choices=["taiko-full"])
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("--dry-run", action="store_true")
    group.add_argument("--apply", action="store_true")
    args = p.parse_args()
    if not args.apply:
        return
    check(sys.flags.isolated and os.getenv("TAIKO_DA2_MODE") == "production")
    sys.path[:0] = [str(BASE / "bot"), str(BASE / "lib")]
    from da2.ops.production import settings, acceptance
    from da2.ops.access import BUDGET

    service, run, _, pin = settings()
    check(pin and os.getuid() == pwd.getpwnam("taiko-" + service).pw_uid)
    for domain in BUDGET[service][1]:
        with acceptance(domain) as cur:
            cur.execute(f"SELECT count(*) FROM {domain}.migration_run WHERE run_id<>%s", (run,))
            check(cur.fetchone() == (0,))
            cur.execute(
                "SELECT set_config('taiko.run_id',%s,true)", ("00000000-0000-0000-0000-000000000000",)
            )
            cur.execute("SELECT da2_endpoint.authorized_run()::text")
            check(cur.fetchone() == (run,))
            cur.execute(f"SELECT count(*) FROM {domain}.migration_run WHERE run_id<>%s", (run,))
            check(cur.fetchone() == (0,))
            cur.execute(
                "SELECT count(*) FROM pg_roles WHERE rolname ~ '^da2_.*_loader$' AND pg_has_role(session_user,oid,'SET')"
            )
            check(cur.fetchone() == (0,))
    print("grants", service, len(BUDGET[service][1]))
    if service == "bot":
        read_scores()
        generate_recommendations()
    elif service == "worker":
        worker()
    elif service == "sync":
        sync()
    else:
        from da2.control import schedule

        check(schedule()[2] == "Asia/Shanghai")
        print("schedule verified, no dispatch")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        for f in traceback.extract_tb(exc.__traceback__)[-7:]:
            print(Path(f.filename).name, f.lineno, f.name)
        print(type(exc).__name__, getattr(exc, "pgcode", None), getattr(exc, "name", None))
        sys.exit(1)
