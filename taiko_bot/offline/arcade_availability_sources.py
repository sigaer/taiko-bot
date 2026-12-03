"""Bounded public evidence collection for the read-only availability audit."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

from bs4 import BeautifulSoup
import requests

OFFICIAL_BASE = "https://taiko.namco-ch.net/taiko/en/songlist/"
CATEGORIES = ("pops", "kids", "anime", "vocaloid", "game", "variety", "classic", "namco")


def parse_official_list(html: bytes, url: str) -> list[dict]:
    """Only positive listing evidence; absence never means removal.

    Keep unlock labels: the official site explicitly retains expired campaigns.
    Do not flatten subtitle/NEW/icon text into the song title.
    """
    soup = BeautifulSoup(html, "html.parser", from_encoding="utf-8")
    songs = []
    for row in soup.select("table tr"):
        heading = row.find("th", recursive=False)
        cells = row.find_all("td", recursive=False)
        if heading is None or len(cells) < 6:
            continue
        levels = [cell.get_text(strip=True) for cell in cells[1:6]]
        if not all(value == "-" or value.isdigit() and 1 <= int(value) <= 10 for value in levels):
            raise ValueError("Unrecognized official difficulty row")
        conditions = [span.get_text(strip=True) for span in heading.select("span")
                      if any(cls.startswith("ico") for cls in span.get("class", []))]
        subtitle = " ".join(p.get_text(" ", strip=True) for p in heading.select("p"))
        for decoration in heading.select("p, span"):
            decoration.decompose()
        title = heading.get_text(" ", strip=True)
        if not title:
            raise ValueError("Official listing has an empty title")
        songs.append({"title": title, "subtitle": subtitle, "levels": levels,
                      "conditions": conditions, "source": url})
    if not songs:
        raise ValueError("Official page contained no recognized songs")
    return songs


def collect_official(directory: Path) -> dict:
    """Eight sequential requests, size/time limits, raw bytes retained for review."""
    directory.mkdir(parents=True, exist_ok=False)
    snapshot = {"fetched_at": datetime.now(timezone.utc).isoformat(),
                "songs": [], "pages": [], "failures": []}
    with requests.Session() as session:
        for category in CATEGORIES:
            url = f"{OFFICIAL_BASE}{category}.php"
            try:
                with session.get(url, timeout=(5, 20), stream=True) as response:
                    response.raise_for_status()
                    chunks, size = [], 0
                    for chunk in response.iter_content(65536):
                        size += len(chunk)
                        if size > 2 * 1024 * 1024:
                            raise ValueError("Official page exceeded 2 MiB limit")
                        chunks.append(chunk)
                    raw = b"".join(chunks)
                (directory / f"{category}.html").write_bytes(raw)
                songs = parse_official_list(raw, url)
                snapshot["songs"].extend(songs)
                snapshot["pages"].append({"url": url, "sha256": hashlib.sha256(raw).hexdigest(),
                                          "rows": len(songs)})
            except (requests.RequestException, ValueError) as error:
                snapshot["failures"].append({"url": url, "error": type(error).__name__})
    (directory / "snapshot.json").write_text(json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n")
    return snapshot
