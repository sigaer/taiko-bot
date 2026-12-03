"""Complete, public-field-only snapshots of the authoritative mainland API."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json

URL = "https://wl-taiko.wahlap.net/api/user/all/songs"
PUBLIC_FIELDS = ("id", "sort", "song_name", "song_name_jp", "subtitle", "type", "tag", "open_day",
                 "level_1", "level_2", "level_3", "level_4", "level_5")


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def positive_int(value):
    if type(value) is int and value > 0:
        return value
    if isinstance(value, str) and value.isascii() and value.isdigit() and int(value) > 0:
        return int(value)
    raise ValueError("Invalid positive catalog integer")


def public_row(row):
    if not isinstance(row, dict):
        raise ValueError("Invalid Wahlap song")
    result = {k: row[k] for k in PUBLIC_FIELDS if k in row}
    if any(type(v) not in (str, int, float, bool, type(None)) for v in result.values()):
        raise ValueError("Invalid Wahlap public field")
    result["id"] = positive_int(row.get("id"))
    if not any(isinstance(result.get(k), str) and result[k].strip() for k in ("song_name", "song_name_jp")):
        raise ValueError("Wahlap song title missing")
    return result


def snapshot_payload(snapshot):
    return {k: snapshot[k] for k in ("source", "query", "total", "rows")}


def validate_snapshot(snapshot):
    if snapshot.get("source") != URL or snapshot.get("complete") is not True:
        raise ValueError("Incomplete or unsupported Wahlap snapshot")
    query = snapshot.get("query")
    if not isinstance(query, dict) or query != {"pageSize": query.get("pageSize"), "sort": 1}:
        raise ValueError("Filtered Wahlap snapshot is not a national roster")
    positive_int(snapshot["query"]["pageSize"])
    total = positive_int(snapshot["total"])
    if not isinstance(snapshot.get("rows"), list) or len(snapshot["rows"]) != total:
        raise ValueError("Wahlap snapshot total mismatch")
    if any(public_row(row) != row for row in snapshot["rows"]):
        raise ValueError("Snapshot contains non-public or non-normalized song fields")
    if datetime.fromisoformat(snapshot["observed_at"]).tzinfo is None:
        raise ValueError("Snapshot time must include timezone")
    if digest(snapshot_payload(snapshot)) != snapshot.get("sha256"):
        raise ValueError("Wahlap snapshot checksum mismatch")
    return snapshot


def fetch_catalog(post, *, headers, page_size=3000, max_pages=10, now=None):
    """Fetch every advertised row before allowing any missing-ID inference.

    Counts include category duplicates. No player filter, token, score or raw
    personalized response is included in the returned evidence.
    """
    positive_int(page_size)
    positive_int(max_pages)
    rows, pages, seen_pages, total = [], [], set(), None
    for number in range(1, max_pages + 1):
        response = post(URL, headers=headers, json={"page": number, "pageSize": page_size, "sort": 1}, timeout=30)
        response.raise_for_status()
        body = response.json()
        data = body.get("data") if isinstance(body, dict) else None
        if not isinstance(data, dict) or not isinstance(data.get("list"), list):
            raise ValueError("Invalid Wahlap catalog response; retain previous state")
        advertised = positive_int(data.get("total"))
        if total is None:
            total = advertised
        if advertised != total or total > page_size * max_pages:
            raise ValueError("Wahlap catalog changed during pagination or exceeds page budget")
        expected = min(page_size, total - len(rows))
        if len(data["list"]) != expected:
            raise ValueError("Incomplete Wahlap page; retain previous state")
        public = [public_row(row) for row in data["list"]]
        page_hash = digest(public)
        if page_hash in seen_pages:
            raise ValueError("Repeated Wahlap page; retain previous state")
        seen_pages.add(page_hash)
        pages.append({"page": number, "rows": len(public), "sha256": page_hash})
        rows.extend(public)
        if len(rows) == total:
            break
    snapshot = {"schema_version": 1, "source": URL, "query": {"pageSize": page_size, "sort": 1},
                "observed_at": now or datetime.now(timezone.utc).isoformat(), "complete": True,
                "total": total, "unique_ids": len({row["id"] for row in rows}), "rows": rows, "pages": pages}
    snapshot["sha256"] = digest(snapshot_payload(snapshot))
    return validate_snapshot(snapshot)
