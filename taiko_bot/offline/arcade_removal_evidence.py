"""Join dated public evidence without converting historical events into live status."""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime
import html
import re
import unicodedata

from .arcade_availability import title_key, titles


def evidence_key(value):
    # Both sources use an explicit double-play marker; never remove it.
    return title_key(html.unescape(value).replace("〖双打〗", "【双打】").translate(str.maketrans({"“": '"', "”": '"'})))


def parse_wiki_removals(text, source):
    """Read AC16 table rows, retaining five difficulties and source line numbers.

    The date is Japan local, as specified by this source. This source is secondary.
    Unknown formatting is rejected, not treated as a missing/removed song.
    """
    events, rejected, current_date = [], [], None
    for line_no, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line.startswith("|"):
            current_date = None
            continue
        cells = [cell.strip() for cell in line.split("|")[1:-1]]
        if len(cells) != 9 or not re.match(r"(?:''\d{2}/\d{1,2}/\d{1,2}''|~)$", cells[0]):
            current_date = None
            # Future dates carry COLOR markup; handle only this explicit variant.
            if len(cells) != 9 or not re.fullmatch(r"''\d{2}/\d{1,2}/\d{1,2}''&br;COLOR\(red\)\{''\(予定\)''\}", cells[0]):
                continue
        date_match = re.search(r"(\d{2})/(\d{1,2})/(\d{1,2})", cells[0])
        if date_match:
            y, m, d = map(int, date_match.groups())
            current_date = datetime(2000 + y, m, d).date().isoformat()
        name = re.match(r"''(.+?)''", cells[1])
        levels = []
        for cell in cells[3:8]:
            stars = re.search(r"★×(\d+)", cell)
            levels.append(stars[1] if stars else "-" if cell == "-" else None)
        if not current_date or not name or None in levels:
            rejected.append({"line": line_no, "reason": "unrecognized_date_title_or_difficulty"})
            continue
        events.append({"title": html.unescape(name[1]), "levels": levels,
                       "effective_at": current_date + "T07:00:00+09:00", "source": source,
                       "source_line": line_no, "scope": "jp_arcade", "kind": "secondary_removal_table"})
    return events, rejected


def parse_official_notices(posts):
    """Extract explicitly dated arcade-removal bullet lists from official posts.

    Reject version-specific lists and unfamiliar wording. Scores/rankings and
    challenge deadlines are deliberately excluded from the effective-date match.
    """
    events, rejected = [], []
    marker = "以下の楽曲がサヨナラ曲となり、期日以降のプレイが出来なくなります。"
    date_pattern = re.compile(r"(20\d{2})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日\s*\([^)]*\)\s*(\d{1,2}):(\d{2})")
    for post in posts:
        text = unicodedata.normalize("NFKC", post["text"])
        start = text.find(marker)
        if start < 0:
            rejected.append({"source": post["url"], "reason": "no_supported_removal_section"})
            continue
        preceding = text[max(0, start - 160):start]
        dates = list(date_pattern.finditer(preceding))
        block = re.split(r"※|上記楽曲|^【|「ドンだーひろば」での対応", text[start + len(marker):], maxsplit=1, flags=re.MULTILINE)[0]
        if not dates or "以前の筐体" in block or "■" in block:
            rejected.append({"source": post["url"], "reason": "date_or_version_scope_requires_review"})
            continue
        y, m, d, hour, minute = map(int, dates[-1].groups())
        stamp = datetime(y, m, d, hour, minute).isoformat() + "+09:00"
        bullets = list(re.finditer(r"^・[ \t]*(?:\n)?([^\n]+)", block, re.MULTILINE))
        if not bullets:
            rejected.append({"source": post["url"], "reason": "no_supported_song_bullets"})
        for bullet in bullets:
            following = block[bullet.end():].strip().splitlines()
            if following and not following[0].startswith(("・", "▼", ".")):
                rejected.append({"source": post["url"], "reason": "wrapped_song_title_requires_review"})
                continue
            name = bullet[1]
            variants = [name.strip()]
            both = re.fullmatch(r"(.+?)\s*\(【双打】を含む\)", name.strip())
            if both:
                variants = [both[1].strip(), "【双打】 " + both[1].strip()]
            for variant in variants:
                events.append({"title": variant, "effective_at": stamp, "source": post["url"],
                               "published": post["published"], "scope": "jp_arcade", "kind": "primary_removal_notice"})
    return events, rejected


def join_removal_evidence(catalog, audit, secondary, primary, *, as_of):
    """Match title + difficulty first; dated primary text corroborates that match.

    Never infer China removal, current playability or permanent removal from a
    historical Japan notice. Re-releases need an independent reviewed observation.
    """
    now = datetime.fromisoformat(as_of)
    if now.tzinfo is None:
        raise ValueError("as_of must include a timezone")
    by_title, notices, owners = defaultdict(list), defaultdict(list), defaultdict(set)
    for song in catalog:
        if str(song.get("shelf_status")) not in ("0", "1"):
            continue
        for key in titles(song):
            levels = tuple(str(song.get(f"level_{i}", "-")) for i in range(1, 6))
            owners[(evidence_key(key), levels)].add(song["id"])
    for event in secondary:
        by_title[evidence_key(event["title"])].append(event)
    for event in primary:
        notices[(evidence_key(event["title"]), event["effective_at"])].append(event)
    songs = {s["id"]: s for s in catalog}
    rows = []
    for base in audit["records"]:
        song = songs[base["id"]]
        keys = {evidence_key(t) for t in titles(song)}
        expected = [str(song.get(f"level_{i}", "-")) for i in range(1, 6)]
        matches, issues, seen = [], [], set()
        for key in sorted(keys):
            candidates = by_title[key]
            if candidates and len(owners[(key, tuple(expected))]) != 1:
                issues.append("ambiguous_catalog_title")
                continue
            for event in candidates:
                if event["levels"] != expected:
                    issues.append("removal_table_difficulty_mismatch")
                    continue
                identity = (key, event["effective_at"])
                if identity in seen:
                    continue
                seen.add(identity)
                matched = {**event, "official_notices": notices[identity],
                           "timing": "effective" if datetime.fromisoformat(event["effective_at"]) <= now else "scheduled"}
                matches.append(matched)
        result = "no_dated_match"
        if matches:
            result = "dated_primary" if all(m["official_notices"] for m in matches) else "dated_secondary"
        if base["classification"] == "overseas_only" and any(m["timing"] == "effective" for m in matches):
            issues.append("historical_removal_needs_relisting_review")
        rows.append({"id": base["id"], "title": base["title"], "original_classification": base["classification"],
                     "cn_catalog_status": base["cn_status"], "result": result,
                     "events": matches, "issues": sorted(set(issues))})
    return {"as_of": as_of, "mode": "read_only_historical_evidence", "records": rows,
            "summary": dict(Counter(r["result"] for r in rows))}
