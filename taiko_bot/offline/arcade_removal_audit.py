"""Produce dated evidence and reviewed observations, without publishing status."""
from __future__ import annotations

import argparse
from collections import Counter
import csv
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

from .arcade_availability_audit import csv_cell, read_snapshot
from .arcade_removal_evidence import join_removal_evidence, parse_official_notices, parse_wiki_removals


def attach_observations(report, observations):
    """Observations annotate evidence; they never replace calculated events."""
    by_id = {r["id"]: r for r in report["records"]}
    seen = set()
    for observation in observations:
        row = by_id.get(observation.get("id"))
        if not row or row["title"] != observation.get("title") or row["id"] in seen:
            raise ValueError("Observation identity is missing, stale or duplicated")
        if not all(observation.get(key) for key in ("kind", "statement", "sources", "limitations")):
            raise ValueError("Observation must include kind, statement, sources and limitations")
        if not isinstance(observation["sources"], list) or not all(isinstance(s, str) and s.startswith("https://") for s in observation["sources"]):
            raise ValueError("Observation sources must be public HTTPS URLs")
        row["reviewed_observation"] = observation
        seen.add(row["id"])


def write_evidence_csv(path, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["虹ID", "曲名", "原候选分类", "日期证据", "公告生效时间（含时区）", "已生效或预告",
                         "日本官方公告", "二手来源", "人工核验类型", "核验结论", "核验来源", "局限", "关联问题"])
        for row in rows:
            note = row.get("reviewed_observation", {})
            values = [row["id"], row["title"], row["original_classification"], row["result"],
                      ";".join(e["effective_at"] for e in row["events"]),
                      ";".join(e["timing"] for e in row["events"]),
                      ";".join(sorted({n["source"] for e in row["events"] for n in e["official_notices"]})),
                      ";".join(sorted({e["source"] for e in row["events"]})),
                      note.get("kind", ""), note.get("statement", ""), ";".join(note.get("sources", [])),
                      note.get("limitations", ""), ";".join(row["issues"])]
            writer.writerow([csv_cell(v) for v in values])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("catalog", "audit", "wiki-text", "observations", "output"):
        parser.add_argument("--" + name, required=True, type=Path)
    parser.add_argument("--notices", required=True, type=Path, action="append", help="Captured official RSS posts JSON")
    parser.add_argument("--wiki-source", required=True, help="Public URL of the secondary dated table")
    parser.add_argument("--as-of", required=True, help="ISO datetime including timezone")
    args = parser.parse_args(argv)
    paths = [args.catalog, args.audit, args.wiki_text, args.observations, *args.notices]
    if any(args.output.resolve().is_relative_to(p.resolve().parent) for p in paths):
        parser.error("Output must be outside all input directories")
    catalog, cat_meta = read_snapshot(args.catalog)
    audit, audit_meta = read_snapshot(args.audit)
    observations, obs_meta = read_snapshot(args.observations)
    if audit["inputs"]["catalog"]["sha256"] != cat_meta["sha256"]:
        raise ValueError("Catalog differs from the original audit; rebuild that audit first")
    if args.wiki_text.stat().st_size > 32 * 1024 * 1024:
        raise ValueError("Wiki snapshot exceeds 32 MiB")
    raw = args.wiki_text.read_bytes()
    metadata = [cat_meta, audit_meta, obs_meta, {"path": str(args.wiki_text.resolve()), "sha256": hashlib.sha256(raw).hexdigest()}]
    secondary, rejected_table = parse_wiki_removals(raw.decode("utf-8"), args.wiki_source)
    posts = {}
    for path in args.notices:
        snapshot, meta = read_snapshot(path)
        metadata.append(meta)
        for post in snapshot["items"]:
            if post["url"] in posts and posts[post["url"]] != post:
                raise ValueError("Conflicting snapshots of the same official post")
            posts[post["url"]] = post
    primary, rejected_posts = parse_official_notices(posts.values())
    report = join_removal_evidence(catalog, audit, secondary, primary, as_of=args.as_of)
    attach_observations(report, observations)
    report.update({"schema_version": 1, "generated_at": datetime.now(timezone.utc).isoformat(),
                   "inputs": metadata, "parser_review": {"table_rows": rejected_table, "official_posts": rejected_posts},
                   "limitations": ["Historical Japan removal events are not current worldwide availability.",
                                   "China observations have independent provenance and do not override the catalog.",
                                   "A later relisting, event mode or stale song identity requires separate review.",
                                   "Wiki source text can be a reconstruction of web excerpts; it is not claimed to be original HTTP bytes."]})
    selected = [r for r in report["records"] if r["original_classification"] in {"pending", "removed_candidate", "conflict"}
                or r.get("reviewed_observation") or r["events"]]
    report["summary"] = {"all_records": report["summary"], "review_records": len(selected),
                         "by_original_classification": {group: dict(Counter(r["result"] for r in selected if r["original_classification"] == group))
                             for group in sorted({r["original_classification"] for r in selected})},
                         "observation_kinds": dict(Counter(r["reviewed_observation"]["kind"] for r in selected if r.get("reviewed_observation")))}
    for meta in metadata:
        if hashlib.sha256(Path(meta["path"]).read_bytes()).hexdigest() != meta["sha256"]:
            raise RuntimeError("Input changed during evidence audit")
    args.output.mkdir(parents=True, exist_ok=False)
    (args.output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (args.output / "summary.json").write_text(json.dumps(report["summary"], ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_evidence_csv(args.output / "review.csv", selected)
    print(json.dumps({"output": str(args.output.resolve()), **report["summary"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
