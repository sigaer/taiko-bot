"""Import only sealed copies, validate scope keys and project into a dedicated offline runtime."""

from base64 import urlsafe_b64encode, b64decode
from collections import Counter
from hashlib import file_digest, sha256
from pathlib import Path
import json
import os
from .db import laboratory
from .engine import Engine
from .runtime import run_id
from .shards import export_shard, _version
from .relations import import_shard
from .growth_promote import promote
from .growth_ledger import import_ledger, promote_ledger


def inventory(root, *, sealed_root=None):
    from .capture_sqlite import manifest

    if (
        root.stat().st_mode & 0o077
        or (root != sealed_root if sealed_root is not None else not root.is_relative_to(Path(os.environ["DA2_TEST_SOCKET"])))
        or root.resolve() != root
    ):
        raise ValueError("private snapshot required")
    seals = {}
    groups = {}
    for family in ("portfolio", "practice", "growth"):
        items = groups[family] = {}
        for path in (root / family).glob("*.sqlite3"):
            if path.resolve() != path:
                raise ValueError("unexpected path")
            _version(path)
            with path.open("rb") as f:
                seals[path.relative_to(root).as_posix()] = file_digest(f, "sha256").digest()
            key = path.stem
            if family == "portfolio":
                encoded = key.removeprefix("player-")
                key = b64decode(encoded + "=" * (-len(encoded) % 4), altchars=b"-_", validate=True).decode()
                if "player-" + urlsafe_b64encode(key.encode()).decode().rstrip("=") != path.stem:
                    raise ValueError("invalid namespace")
            if not key or key in items:
                raise ValueError("duplicate or empty scope")
            items[key] = path
    return manifest(seals), groups, seals


def scopes(root, *, verified_scope=None, sealed_root=None):
    stamp, groups, seals = inventory(root, sealed_root=sealed_root)
    captured = (root / "sealed").read_text()
    if captured != stamp:
        # Replaying a v1 batch requires the independent check_snapshot receipt.
        if verified_scope != stamp or captured != sha256(b"".join(sorted(seals.values()))).hexdigest():
            raise ValueError("unsealed snapshot")
        stamp = captured
    return stamp, groups, seals


def ingest(conn, root, family, project=False, *, verified_scope=None, sealed_root=None, writer=None):
    stamp, groups, seals = scopes(root, verified_scope=verified_scope, sealed_root=sealed_root)
    if sealed_root is not None and stamp != verified_scope:
        raise ValueError("unexpected closed watermark")
    domain = {"portfolio": "portfolio", "practice": "score", "growth": "growth"}[family]
    e = Engine(conn, domain, "sqlite-offline", stamp, "ledger-1" if family == "growth" else "shard-2")
    stats = Counter()
    tables = Counter()
    report = dict(
        run=e.run, family=family, target=run_id() if project else None, partitions=stats, rows=tables
    )
    print(json.dumps(report), flush=True)
    if family == "growth":
        status = import_ledger(
            e, groups[family]["growth"], expected_hash=seals["growth/growth.sqlite3"].hex()
        )
        stats[status] += 1
        if project and status == "verified":
            report["ledger"] = promote_ledger(conn, e.run, writer=writer)
        return report
    for i, (key, path) in enumerate(sorted(groups[family].items(), key=lambda kv: kv[1].stat().st_size), 1):
        try:
            shard = export_shard(path, family, key)
            if shard.source_sha256 != seals[path.relative_to(root).as_posix()].hex():
                raise ValueError("snapshot changed after verification")
            status = import_shard(e, shard)
        except Exception as exc:
            stats["blocked_" + type(exc).__name__] += 1
            e.block(family + "/" + sha256(key.encode()).hexdigest(), "shard_conversion")
            continue
        stats[status] += 1
        if status == "verified":
            tables.update({t: len(rows) for t, rows in shard.tables.items()})
            stats["empty"] += int(not shard.tables)
            if project:
                result = promote(conn, family, e.run, key, writer=writer)
                stats["resumed" if result["resumed"] else "projected"] += 1
        if i % 10 == 0:
            print(json.dumps(report), flush=True)
    return report


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("family", choices=("practice", "portfolio", "growth"))
    parser.add_argument("--project", action="store_true")
    parser.add_argument("--verified-scope", help="SHA-256 from check_snapshot for the original v1 run only")
    args = parser.parse_args()
    if os.environ["DA2_TEST_DB"] != "da2_offline_test":
        raise ValueError("private offline instance required")
    with laboratory() as conn:
        result = ingest(conn, args.root, args.family, args.project, verified_scope=args.verified_scope)
        print(json.dumps(result))
        if any(k.startswith("blocked") or k in ("failed", "quarantined") for k in result["partitions"]):
            raise SystemExit(2)
