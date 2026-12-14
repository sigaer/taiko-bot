"""Reconcile an immutable score run without printing any player, path or credential."""

from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
from zipfile import ZipFile
from .db import laboratory, transaction


def summary(cur, run):
    cur.execute(
        """SELECT partition_key,status,expected_count,imported_count,expected_hash,actual_hash
        FROM score.partition WHERE run_id=%s ORDER BY partition_key COLLATE "C" """,
        (run,),
    )
    totals = defaultdict(Counter)
    hashes = defaultdict(lambda: [sha256(), sha256()])
    for key, status, n, m, h, g in cur:
        group = key.split("/")[0]
        totals[group].update({status: 1, "expected": n, "imported": m, "mismatch": int(n != m or h != g)})
        for digest, count, value in zip(hashes[group], (n, m), (h, g)):
            digest.update(f"{key}\t{count}\t{value}\n".encode())
    for group, (a, b) in hashes.items():
        totals[group]["expected_sha256"] = a.hexdigest()
        totals[group]["actual_sha256"] = b.hexdigest()
    cur.execute("SELECT issue,count(*) FROM score.difference WHERE run_id=%s GROUP BY issue", (run,))
    totals["issues"] = dict(cur.fetchall())
    for table in (
        "source",
        "head",
        "commit_record",
        "tombstone",
        "raw_record",
        "material",
        "observation",
        "chart_score",
        "field_value",
        "deleted_bundle",
        "deleted_file",
    ):
        cur.execute(f"SELECT count(*) FROM score.{table} WHERE run_id=%s", (run,))
        totals["counts"][table] = cur.fetchone()[0]
    cur.execute(
        """SELECT sum(byte_size) FROM score.material JOIN score.raw_record USING(run_id,partition_key,source_id,digest)
        WHERE run_id=%s""",
        (run,),
    )
    totals["counts"]["logical_bytes"] = int(cur.fetchone()[0] or 0)
    cur.execute(
        """SELECT kind,current_present,count(distinct source_id),count(*) FILTER(WHERE ordinal>0)
              FROM score.source LEFT JOIN score.observation USING(run_id,partition_key,source_id)
              WHERE run_id=%s GROUP BY kind,current_present""",
        (run,),
    )
    totals["by_source"] = [dict(kind=k, current=b, sources=n, history_references=h) for k, b, n, h in cur]
    return dict(totals)


def recovery(cur, run, backups=(), archives=()):
    cur.execute(
        "SELECT source_id,parent_id FROM score.commit_record WHERE run_id=%s AND parent_state='missing'",
        (run,),
    )
    parents = set(cur)
    cur.execute(
        "SELECT reference,detail FROM score.source_gap WHERE run_id=%s AND issue='orphan_object'", (run,)
    )
    orphans = {k: int(n) for k, n in cur}
    counts = Counter(
        distinct_missing_parents=len(parents),
        orphan_bytes=sum(orphans.values()),
        matches_parent=0,
        matches_orphan=0,
        bad_deleted_files=0,
    )

    def examine(raw):
        if len(raw) in orphans.values() and sha256(raw).hexdigest() in orphans:
            counts["matches_orphan"] += 1
        if b'"commitId"' not in raw or b'"identity"' not in raw:
            return
        try:
            obj = json.loads(raw)
        except (ValueError, RecursionError):
            return
        if not isinstance(obj, dict):
            return
        src = obj.get("source", obj)
        if isinstance(src, dict) and isinstance(src.get("files"), dict):
            counts["manifest_candidates"] += 1
            if (src.get("identity"), src.get("commitId")) in parents:
                counts["matches_parent"] += 1

    groups = defaultdict(dict)
    cur.execute(
        """SELECT bundle,logical_name,digest,original_bytes FROM score.deleted_file WHERE run_id=%s""", (run,)
    )
    for bundle, name, digest, raw in cur:
        raw = bytes(raw)
        if sha256(raw).hexdigest() != digest:
            counts["bad_deleted_files"] += 1
        counts["deleted_bytes"] += len(raw)
        groups[bundle][name] = (digest, len(raw), json.loads(raw) if name == "backup.json" else None)
        examine(raw)
    for bundle, files in groups.items():
        if "backup.json" not in files:
            counts["unmanifested_bundles"] += 1
            continue
        meta = files["backup.json"][2]
        sid = meta["identity"]
        expected = {
            sid + "data.json" if k == "current" else sid + "/" + k.removeprefix("history/"): v
            for k, v in meta["source"]["files"].items()
        }
        expected.update({sid + "/" + k: v for k, v in meta["archives"].items()})
        if "practiceEvidence" in meta:
            expected["practice-evidence.sqlite3"] = meta["practiceEvidence"]
        valid = (
            meta["schema"] == 1
            and sid == meta["source"]["identity"]
            and bundle == sid + "-" + meta["backupKey"]
        )
        valid = valid and all(
            k in files and files[k][:2] == (v["sha256"], v["bytes"]) for k, v in expected.items()
        )
        counts["extra_files"] += len(files.keys() - expected.keys() - {"backup.json"})
        counts["verified_backup_references" if valid else "unverified_backup_references"] += len(expected)
        counts["verified_manifests" if valid else "invalid_manifests"] += 1
    for root in backups:
        for path in Path(root).rglob("*.json"):
            if (
                path.is_symlink()
                or not path.is_file()
                or not path.resolve().is_relative_to(Path(root).resolve())
            ):
                continue
            counts["backup_json"] += 1
            examine(path.read_bytes())
    for path in archives:
        with ZipFile(path) as archive:
            for member in archive.infolist():
                if member.filename.endswith(".json"):
                    counts["archive_json"] += 1
                    examine(archive.read(member))
    return dict(counts)


if __name__ == "__main__":
    import argparse

    cli = argparse.ArgumentParser()
    cli.add_argument("run")
    cli.add_argument("--backups", action="append", default=[])
    cli.add_argument("--archive", action="append", default=[])
    args = cli.parse_args()
    with laboratory() as conn, transaction(conn, "score", "loader") as cur:
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        print(
            json.dumps(
                dict(
                    run=args.run,
                    **summary(cur, args.run),
                    recovery=recovery(cur, args.run, args.backups, args.archive),
                ),
                indent=2,
                sort_keys=True,
            )
        )
