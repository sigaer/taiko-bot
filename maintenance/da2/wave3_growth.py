"""Project the sealed ledger and per-player shards using a separate, scoped role."""

from contextlib import closing, contextmanager
from pathlib import Path

from da2.db import transaction
from da2.growth_rules import FILES
from da2.import_growth import scopes, ingest
from da2.engine import Engine
from da2.shards import export_shard
from da2.relations import import_shard
from da2.growth_promote import promote
from da2.runtime import activate
from wave3 import ROOT, RUN, admin, require

SEALED = Path("/var/tmp/da2-window-lab.C931zmi6/final")
STAMP = "770ca2c7f83c4b47b6d64990f03aea1f5e72790c3adb467866f7dc5ad507e368"


def run(conn, apply):
    stamp, groups, seals = scopes(SEALED, sealed_root=SEALED)
    require(stamp == STAMP and SEALED.stat().st_uid == 0)
    rules = {name: (ROOT / "taiko_bot/makina" / name).read_bytes() for name in FILES}
    for name, raw in rules.items():
        require(
            raw
            == (
                Path("/opt/taiko-bot/current/lib/python3.11/site-packages/taiko_bot/makina") / name
            ).read_bytes()
        )
    sizes = {"portfolio": 115, "practice": 111, "growth": 1}
    require({k: len(v) for k, v in groups.items()} == sizes)
    print(stamp, sizes)
    if not apply:
        return
    with closing(admin()) as app:

        @contextmanager
        def writer(domain, *, readonly=False):
            require(not readonly and domain in ("score", "portfolio", "growth"))
            with transaction(app, domain) as cur:
                cur.execute(f"SET LOCAL search_path=pg_catalog,{domain}")
                cur.execute("SELECT set_config('taiko.run_id',%s,true)", (RUN,))
                cur.execute(f"SELECT source_system FROM {domain}.migration_run WHERE run_id=%s", (RUN,))
                require(cur.fetchone() == ("runtime",))
                yield cur

        for family, domain in [("growth", "growth"), ("practice", "score"), ("portfolio", "portfolio")]:
            activate(conn, domain, RUN, rules=rules if domain == "growth" else None)
            if family == "portfolio":
                portfolio(conn, groups[family], seals, writer)
                continue
            result = ingest(
                conn, SEALED, family, project=True, verified_scope=STAMP, sealed_root=SEALED, writer=writer
            )
            require(result["run"] != RUN and result["partitions"]["verified"] == sizes[family])
            print("projected", family, result["partitions"], result.get("ledger", {}).get("rows"))


def portfolio(conn, paths, seals, writer):
    """Resume the existing typed pages. Only new pages use the line-based mapping."""
    with transaction(conn, "portfolio", "loader") as cur:
        cur.execute(
            """SELECT scope_key,source_hash,run_id FROM portfolio.shard JOIN
            portfolio.migration_run USING(run_id) WHERE source_system='sqlite-offline'
            AND mapping_version='shard-2' AND source_snapshot=%s""",
            (STAMP,),
        )
        old = {k: (h, r) for k, h, r in cur}
    require(old.keys() <= paths.keys())
    compact = Engine(conn, "portfolio", "sqlite-offline", STAMP, "shard-lines-3")
    count = resumed = 0
    for i, (key, path) in enumerate(sorted(paths.items(), key=lambda kv: kv[1].stat().st_size), 1):
        checksum = seals[path.relative_to(SEALED).as_posix()].hex()
        if key in old:
            digest, source = old[key]
            require(digest == checksum)
        else:
            data = export_shard(path, "portfolio", key)
            require(checksum == data.source_sha256)
            require(import_shard(compact, data, lines_only=True) == "verified")
            source = compact.run
        receipt = promote(conn, "portfolio", source, key, writer=writer)
        require(receipt["source_sha256"] == checksum and receipt["run_id"] == RUN)
        count += receipt["rows"]
        resumed += int(receipt["resumed"])
        if i % 10 == 0 or i == len(paths):
            print("portfolio", i, "rows", count, "resumed", resumed)
    require(count == 6428)
