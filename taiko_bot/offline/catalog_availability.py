"""Single mainland decision point with independently attributed overseas evidence."""
from __future__ import annotations

from collections import Counter, defaultdict
from copy import deepcopy

from taiko_bot.catalog_identity import canonical_song_id, identity_map
from .arcade_availability import audit_catalog
from .wahlap_catalog import URL, digest, validate_snapshot

WIKI_URL = "https://taiko.wiki/api/song"


def chart_levels(row):
    from taiko_bot.regional_progress import valid_star
    return {str(i): value for i in range(1, 6)
            if (value := valid_star(row.get(f"level_{i}"))) is not None}


def apply_mainland_snapshot(songs, snapshot, *, annotate=True):
    """Apply only a complete API observation, after canonical ID reconciliation."""
    validate_snapshot(snapshot)
    aliases = identity_map(songs)
    catalog_ids = {int(s["id"]) for s in songs}
    by_canonical = defaultdict(set)
    levels_by_canonical = {}
    for row in snapshot["rows"]:
        sid = canonical_song_id(row["id"], aliases)
        by_canonical[sid].add(row["id"])
        levels = chart_levels(row)
        if sid in levels_by_canonical and levels_by_canonical[sid] != levels:
            raise ValueError("Conflicting Wahlap course levels for the same song")
        levels_by_canonical[sid] = levels
    if set(by_canonical) - catalog_ids:
        raise ValueError("Wahlap IDs missing after catalog merge; refuse partial availability update")
    for song in songs:
        api_ids = sorted(by_canonical[int(song["id"])])
        arcade = str(song.get("shelf_status")) in ("0", "1") or bool(api_ids)
        # Never infer a modern arcade identity from a low integer alone.
        if arcade:
            song["shelf_status"] = 0 if api_ids else 1
        # The updater writes this intermediate catalog before enrichment.
        # Refresh CN evidence there too, while keeping the previous overall
        # classification for the final change report and independent Wiki proof.
        previous = song.get("arcade_availability", {})
        prior = previous.get("cn", {})
        last_seen = prior.get("last_seen_at")
        if prior.get("status") == "available":
            last_seen = prior.get("observed_at") or last_seen
        cn = {"status": "available" if api_ids else "absent" if arcade else "not_applicable",
              "source": snapshot["source"], "observed_at": snapshot["observed_at"],
              "freshness": "live", "snapshot_sha256": snapshot["sha256"], "api_ids": api_ids,
              "levels": levels_by_canonical.get(int(song["id"]), {})}
        if api_ids or last_seen:
            cn["last_seen_at"] = snapshot["observed_at"] if api_ids else last_seen
        song["arcade_availability"] = {**({} if annotate else previous), "schema_version": 1, "cn": cn}


def retain_mainland(songs, previous):
    """A Wiki or OurTaiko refresh cannot add, remove or re-date a CN offering."""
    by_id = {s["id"]: s for s in previous}
    for song in songs:
        old = by_id.get(song["id"], {})
        if "shelf_status" in old:
            song["shelf_status"] = old["shelf_status"]
        prior = old.get("arcade_availability", {})
        cn = prior.get("cn")
        if cn:
            cn = {**cn, "freshness": "cache"}
        else:
            cn = {"status": "unknown", "source": URL, "observed_at": None,
                  "freshness": "unavailable", "api_ids": [], "levels": {}}
        song["arcade_availability"] = {**prior, "schema_version": 1, "cn": cn}


def annotate_availability(songs, snapshot, wiki, wiki_evidence):
    """Return annotated copies and a public evidence report; inputs are immutable.

    Wiki API flags remain candidates, never override Wahlap and never establish
    a removal date or worldwide scope. Missing/stale evidence remains visible.
    """
    result = deepcopy(songs)
    previous = {int(s["id"]): s.get("arcade_availability", {}).get("classification") for s in songs}
    if snapshot is not None:
        apply_mainland_snapshot(result, snapshot)
    audit = audit_catalog(result, wiki)
    by_id = {r["id"]: r for r in audit["records"]}
    wiki_meta = {"source": WIKI_URL, "snapshot_sha256": digest(wiki), **wiki_evidence}
    wiki_by_id = {str(s.get("songNo")): s for s in wiki}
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
            courses = []
            for match in row["wiki_matches"]:
                if not match["accepted"]:
                    continue
                source = wiki_by_id[match["song_no"]].get("courses") or {}
                courses.append(chart_levels({f"level_{i}": (source.get(name) or {}).get("level")
                                             for i, name in enumerate(("easy", "normal", "hard", "oni", "ura"), 1)}))
            overseas["levels"] = courses[0] if courses and all(c == courses[0] for c in courses) else {}
            if evidence["cn"]["status"] == "unknown":
                classification = "pending"
            elif evidence["cn"]["status"] == "available":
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
