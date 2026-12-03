"""Generate a reproducible report outside production, without a publish mode."""
from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

from .arcade_availability import audit_catalog
from .arcade_availability_sources import collect_official

LABELS = {"available": "在架候选", "absent": "国行不在架", "unknown": "待确认",
          "removed": "下架候选", "cn_available": "国行实装", "overseas_only": "海外实装候选",
          "removed_candidate": "下架候选（待核验日期）", "pending": "待确认", "conflict": "状态冲突",
          "unresolved": "未解决", "wiki_provisional": "Wiki候选证据",
          "official_listing_provisional": "官方曲目表候选证据", "conflicting": "来源冲突"}

ISSUES = {"duplicate_wiki_id": "Wiki编号重复", "wiki_title_mismatch": "同编号曲名不一致",
          "wiki_play_mode_mismatch": "单双打身份不一致", "wiki_not_modern_arcade": "Wiki缺少新街机版本标记",
          "wiki_missing_removal_flag": "Wiki缺少有效删除标记", "official_difficulty_mismatch": "官网同名曲难度不一致",
          "official_title_ambiguous": "官网同名曲对应多个本地编号", "official_conditional_listing": "活动或解禁条件待核验",
          "wiki_removal_conflict": "Wiki记录间删除标记冲突", "wiki_removal_undated": "Wiki删除标记没有生效日期",
          "wiki_removed_but_official_listed": "Wiki标记下架但官网仍收录", "cn_available_but_wiki_removed": "国行在架但Wiki标记下架",
          "no_linked_evidence": "缺少已关联证据"}


def issue_label(issue):
    code, separator, detail = issue.partition(":")
    return ISSUES.get(code, code) + (separator + detail if separator else "")


def read_snapshot(path):
    path = path.resolve(strict=True)
    if path.stat().st_size > 32 * 1024 * 1024:
        raise ValueError("Input snapshot exceeds 32 MiB")
    raw = path.read_bytes()
    data = json.loads(raw)
    return data, {"path": str(path), "sha256": hashlib.sha256(raw).hexdigest(),
                  "mtime_utc": datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat()}


def csv_cell(value):
    text = str(value if value is not None else "")
    return "'" + text if text.lstrip().startswith(("=", "+", "-", "@")) else text


def write_csv(path, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["虹ID", "曲名", "国行状态", "建议分类", "海外候选状态", "证据级别",
                         "Wiki编号", "Wiki删除标记", "官网来源", "待核验事项", "仅同名候选编号"])
        for row in rows:
            values = [row["nijiiro_id"], row["title"], "国行在架" if row["cn_status"] == "available" else "国行不在架",
                      LABELS[row["classification"]], LABELS[row["arcade_status"]], LABELS[row["evidence_grade"]],
                      ";".join(m["song_no"] for m in row["wiki_matches"]),
                      ";".join(str(m["isDeleted"]) for m in row["wiki_matches"]),
                      ";".join(sorted({m["source"] for m in row["official_matches"]})),
                      ";".join(issue_label(issue) for issue in row["issues"]),
                      ";".join(m["song_no"] for m in row["wiki_title_candidates"])]
            writer.writerow([csv_cell(value) for value in values])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", required=True, type=Path)
    parser.add_argument("--wiki", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path, help="New directory outside input directories")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--fetch-official", action="store_true")
    group.add_argument("--official-snapshot", type=Path)
    args = parser.parse_args(argv)
    inputs = [args.catalog, args.wiki] + ([args.official_snapshot] if args.official_snapshot else [])
    if any(args.output.resolve().is_relative_to(path.resolve().parent) for path in inputs):
        parser.error("Output must be outside all input directories")
    songs, catalog_meta = read_snapshot(args.catalog)
    wiki, wiki_meta = read_snapshot(args.wiki)
    for data, field in ((songs, "id"), (wiki, "songNo")):
        if not isinstance(data, list) or not data or not all(isinstance(row, dict) and field in row for row in data):
            raise ValueError("Invalid catalog snapshot")
    if len({str(s["id"]) for s in songs}) != len(songs):
        raise ValueError("Duplicate canonical catalog IDs")
    args.output.mkdir(parents=True, exist_ok=False)
    official, official_meta = None, None
    if args.fetch_official:
        official = collect_official(args.output / "official")
        _, official_meta = read_snapshot(args.output / "official/snapshot.json")
    elif args.official_snapshot:
        official, official_meta = read_snapshot(args.official_snapshot)
    report = audit_catalog(songs, wiki, official)
    report["generated_at"] = datetime.now(timezone.utc).isoformat()
    report["inputs"] = {"catalog": catalog_meta, "wiki": wiki_meta, "official": official_meta}
    report["limitations"] = [
        "Candidate report only; no production catalog, IDs or private data are modified.",
        "Wiki deletion flags have no effective date; removed_candidate needs notice/date review.",
        "An official listing does not prove availability in every region or for every player.",
        "Missing pages/rows never imply removal; equal titles alone never create a Wiki identity mapping.",
        "Official list rows may be stale; compare dated notices before publishing status changes.",
    ]
    # Recheck actual input bytes after network work, not just mtime/size.
    for metadata in (catalog_meta, wiki_meta, official_meta):
        if metadata and read_snapshot(Path(metadata["path"]))[1]["sha256"] != metadata["sha256"]:
            raise RuntimeError("Input changed during audit; rerun with a fresh output directory")
    (args.output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    absent = [r for r in report["records"] if r["cn_status"] == "absent"]
    write_csv(args.output / "cn-absent.csv", absent)
    write_csv(args.output / "conflicts.csv", [r for r in report["records"]
              if r["classification"] == "conflict" or r["evidence_grade"] == "conflicting"])
    write_csv(args.output / "review.csv", [r for r in report["records"]
              if r["cn_status"] == "absent" and r["classification"] != "overseas_only"
              or r["classification"] == "conflict" or r["evidence_grade"] == "conflicting"])
    (args.output / "summary.json").write_text(json.dumps(report["summary"], ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(args.output.resolve()), **report["summary"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
