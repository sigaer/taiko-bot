"""Pure candidate classification shared by audits and catalog evidence metadata.

Wiki removal flags are undated community evidence, not proof of worldwide
removal. All results remain candidates until the report is reviewed.
"""
from __future__ import annotations

from collections import Counter, defaultdict
import re
import unicodedata


def title_key(value) -> str:
    # Preserve punctuation and double-play markers to avoid merging versions.
    text = unicodedata.normalize("NFKC", str(value or ""))
    text = text.translate(str.maketrans({"’": "'", "‘": "'", "‐": "-", "‑": "-"}))
    return re.sub(r"\s+", "", text).casefold()


def titles(row, *, wiki=False):
    fields = ("title", "titleZhCN", "titleEn") if wiki else ("song_name_jp", "song_name")
    return {title_key(row.get(key)) for key in fields if row.get(key)}


def flag(value):
    # None / malformed values must not be coerced to false.
    return int(value) if type(value) in (int, str) and value in (0, 1, "0", "1") else None


def double_play(keys):
    return any(key.startswith("【双打】") for key in keys)


def official_matches(song, rows):
    expected = [str(song.get(f"level_{i}", "-")) for i in range(1, 6)]
    return [row for row in rows if row.get("levels") == expected
            and double_play(titles(song)) == double_play({title_key(row["title"])})]


def audit_catalog(songs, wiki, official=None):
    """Return candidates and evidence without modifying any input objects."""
    official = official or {"songs": [], "failures": []}
    wiki_by_id, wiki_by_title, official_by_title = defaultdict(list), defaultdict(list), defaultdict(list)
    for row in wiki:
        wiki_by_id[str(row.get("songNo"))].append(row)
        for key in titles(row, wiki=True):
            wiki_by_title[key].append(row)
    for row in official["songs"]:
        official_by_title[title_key(row["title"])].append(row)
    catalog_titles = defaultdict(set)
    for song in songs:
        for key in titles(song):
            catalog_titles[key].add(song["id"])
    records, historical = [], []
    for song in sorted(songs, key=lambda item: int(item["id"])):
        shelf = str(song.get("shelf_status"))
        if shelf not in ("0", "1"):
            old_arcade_ids = [sid for sid in song.get("legacy_ids", []) if 0 < int(sid) < 100000]
            if old_arcade_ids:
                historical.append({"id": song["id"], "title": song.get("song_name_jp") or song.get("song_name"),
                                   "legacy_arcade_ids": old_arcade_ids,
                                   "reason": "historical_identity_requires_separate_review"})
            continue
        row = {"id": song["id"], "nijiiro_id": song.get("nijiiro_id"),
               "title": song.get("song_name_jp") or song.get("song_name"),
               "cn_status": "available" if shelf == "0" else "absent",
               "arcade_status": "unknown", "classification": "pending",
               "evidence_grade": "unresolved", "wiki_matches": [], "wiki_title_candidates": [],
               "official_matches": [], "issues": []}
        keys = titles(song)
        mapping = [(str(song.get("nijiiro_id")), "nijiiro_id")] if song.get("nijiiro_id") else []
        mapping.extend((str(key), "wiki_song_nos") for key in song.get("wiki_song_nos", []))
        seen, accepted = set(), []
        for source_id, method in mapping:
            if source_id in seen:
                continue
            seen.add(source_id)
            found = wiki_by_id[source_id]
            if len(found) > 1:
                row["issues"].append("duplicate_wiki_id:" + source_id)
                continue
            for evidence in found:
                match = {"song_no": source_id, "title": evidence.get("title"), "method": method,
                         "isDeleted": flag(evidence.get("isDeleted")),
                         "isAsiaBanned": flag(evidence.get("isAsiaBanned")),
                         "isKrBanned": flag(evidence.get("isKrBanned")), "accepted": False}
                if double_play(keys) != double_play(titles(evidence, wiki=True)):
                    row["issues"].append("wiki_play_mode_mismatch:" + source_id)
                elif not keys & titles(evidence, wiki=True):
                    row["issues"].append("wiki_title_mismatch:" + source_id)
                elif "NAC" not in (evidence.get("version") or []):
                    row["issues"].append("wiki_not_modern_arcade:" + source_id)
                elif match["isDeleted"] is None:
                    row["issues"].append("wiki_missing_removal_flag:" + source_id)
                else:
                    match["accepted"] = True
                    accepted.append(match["isDeleted"])
                row["wiki_matches"].append(match)
        candidate_ids = set()
        for key in sorted(keys):
            for candidate in wiki_by_title[key]:
                source_id = str(candidate.get("songNo"))
                if source_id not in seen and source_id not in candidate_ids:
                    row["wiki_title_candidates"].append({"song_no": source_id, "title": candidate.get("title"),
                                                        "isDeleted": flag(candidate.get("isDeleted"))})
                    candidate_ids.add(source_id)
        listing_rows = [r for key in sorted(keys) for r in official_by_title[key]]
        matched = official_matches(song, listing_rows)
        if listing_rows and not matched:
            row["issues"].append("official_difficulty_mismatch")
        ambiguous = any(len(catalog_titles[key]) > 1 for key in keys if official_by_title[key])
        if ambiguous and matched:
            row["issues"].append("official_title_ambiguous")
        for evidence in matched:
            if evidence not in row["official_matches"]:
                row["official_matches"].append(evidence)
        # Campaigns may be expired; SECRET/CODE also need separate unlock review.
        active_listing = any(not set(e.get("conditions", [])) & {"CAMPAIGN", "SECRET", "CODE"}
                             for e in matched) and not ambiguous
        if matched and not active_listing and not ambiguous:
            row["issues"].append("official_conditional_listing")
        identity_blocked = any(issue.startswith(("duplicate_wiki_id:", "wiki_title_mismatch:", "wiki_play_mode_mismatch:",
                                                "wiki_not_modern_arcade:")) for issue in row["issues"])
        if len(set(accepted)) > 1:
            row["issues"].append("wiki_removal_conflict")
        elif not identity_blocked and accepted:
            row["arcade_status"] = "removed" if accepted[0] else "available"
            row["evidence_grade"] = "wiki_provisional"
            if accepted[0]:
                row["issues"].append("wiki_removal_undated")
        if active_listing:
            if row["arcade_status"] == "removed":
                row["arcade_status"] = "unknown"
                row["issues"].append("wiki_removed_but_official_listed")
                row["evidence_grade"] = "conflicting"
            elif not identity_blocked and "wiki_removal_conflict" not in row["issues"]:
                row["arcade_status"] = "available"
                row["evidence_grade"] = "official_listing_provisional"
        if row["cn_status"] == "available":
            row["classification"] = "cn_available"
            if row["arcade_status"] == "removed":
                # Owner policy: national API state is authoritative. Overseas
                # evidence is retained independently, not a national veto.
                row["issues"].append("cn_available_but_wiki_removed")
        elif row["arcade_status"] == "available":
            row["classification"] = "overseas_only"
        elif row["arcade_status"] == "removed":
            row["classification"] = "removed_candidate"
        if not row["wiki_matches"] and not row["official_matches"]:
            row["issues"].append("no_linked_evidence")
        records.append(row)
    absent = [r for r in records if r["cn_status"] == "absent"]
    return {"schema_version": 1, "mode": "read_only_candidates", "summary": {
        "arcade_records": len(records), "cn_absent_records": len(absent),
        "cn_absent_classifications": dict(sorted(Counter(r["classification"] for r in absent).items())),
        "all_conflicts": sum(r["classification"] == "conflict" or r["evidence_grade"] == "conflicting" for r in records),
        "historical_identity_records": len(historical),
        "official_fetch_failures": len(official.get("failures", [])),
        "cn_absent_evidence_grades": dict(sorted(Counter(r["evidence_grade"] for r in absent).items())),
    }, "records": records, "historical_identity_review": historical}
