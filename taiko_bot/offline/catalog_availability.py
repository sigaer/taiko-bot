"""Single mainland decision point with independently attributed overseas evidence."""
from __future__ import annotations

from collections import Counter, defaultdict
from copy import deepcopy

from taiko_bot.catalog_identity import canonical_song_id, identity_map
from .arcade_availability import audit_catalog
from .wahlap_catalog import digest, validate_snapshot

WIKI_URL = "https://taiko.wiki/api/song"


def apply_mainland_snapshot(songs, snapshot, *, annotate=True):
    """Apply only a complete API observation, after canonical ID reconciliation."""
    validate_snapshot(snapshot)
    aliases = identity_map(songs)
    catalog_ids = {int(s["id"]) for s in songs}
    by_canonical = defaultdict(set)
    for row in snapshot["rows"]:
        by_canonical[canonical_song_id(row["id"], aliases)].add(row["id"])
    if set(by_canonical) - catalog_ids:
        raise ValueError("Wahlap IDs missing after catalog merge; refuse partial availability update")
    for song in songs:
        api_ids = sorted(by_canonical[int(song["id"])])
        arcade = str(song.get("shelf_status")) in ("0", "1") or bool(api_ids)
        # Never infer a modern arcade identity from a low integer alone.
        if arcade:
            song["shelf_status"] = 0 if api_ids else 1
        if not annotate:
            continue
        song["arcade_availability"] = {
            "schema_version": 1,
            "cn": {"status": "available" if api_ids else "absent" if arcade else "not_applicable",
                   "source": snapshot["source"], "observed_at": snapshot["observed_at"],
                   "snapshot_sha256": snapshot["sha256"], "api_ids": api_ids},
        }


def annotate_availability(songs, snapshot, wiki, wiki_evidence):
    """Return annotated copies and a public evidence report; inputs are immutable.

    Wiki API flags remain candidates, never override Wahlap and never establish
    a removal date or worldwide scope. Missing/stale evidence remains visible.
    """
    result = deepcopy(songs)
    previous = {int(s["id"]): s.get("arcade_availability", {}).get("classification") for s in songs}
    apply_mainland_snapshot(result, snapshot)
    audit = audit_catalog(result, wiki)
    by_id = {r["id"]: r for r in audit["records"]}
    wiki_meta = {"source": WIKI_URL, "snapshot_sha256": digest(wiki), **wiki_evidence}
    changes, counts = [], Counter()
    for song in result:
        evidence = song["arcade_availability"]
        row = by_id.get(song["id"])
        if row is None:
            classification, overseas = "non_arcade", {"status": "not_applicable"}
        else:
            status = row["arcade_status"]
            overseas = {**wiki_meta, "status": {"available": "available_candidate", "removed": "removed_candidate"}.get(status, "unknown"),
                        "matches": row["wiki_matches"], "issues": row["issues"]}
            if evidence["cn"]["status"] == "available":
                classification = "cn_available"
            elif status == "available":
                classification = "overseas_only_candidate"
            elif status == "removed":
                classification = "removed_candidate"
            else:
                classification = "pending"
        evidence.update(classification=classification, overseas=overseas)
        counts[classification] += 1
        if previous[int(song["id"])] != classification:
            changes.append({"id": song["id"], "before": previous[int(song["id"])], "after": classification})
    report = {"schema_version": 1, "policy": "wahlap_authoritative_cn_wiki_provisional_overseas",
              "wahlap": snapshot, "wiki": wiki_meta, "counts": dict(counts), "changes": changes,
              "limitations": ["Wahlap API membership defines mainland availability by owner policy.",
                              "Wiki flags have no removal date and may be stale, regional or event-specific.",
                              "No worldwide removal is inferred from an undated API flag."]}
    return result, report
