"""Publish only Taiko venue facts, never player profiles or raw ZIv pages."""
from __future__ import annotations

import asyncio
import contextlib
from datetime import date
import json
import logging
import os
import re
import time

import httpx

from ..arcade_reply import CityShopEntry, CityShopQueryResult
from ..arcade_world import WORLD, REFRESH_SECONDS
from . import arcade_map

URL = "https://raw.githubusercontent.com/JonathanLiu1401/Arcade-Maps/main/data_raw/ziv.json"
VERSIONS = {"taiko_asia": "亚版虹鼓", "taiko_jp": "日版虹鼓", "taiko_us": "美版虹鼓"}
log = logging.getLogger(__name__)


def _text(value, limit):
    text = " ".join(str(value or "").replace("\x00", "").split())
    return text.replace("[", "［").replace("]", "］")[:limit].rstrip()


def parse_snapshot(data: bytes | bytearray) -> CityShopQueryResult:
    rows = json.loads(data)
    if not isinstance(rows, list):
        raise ValueError("expected an Arcade-Maps list")
    shops = {}
    dates = []
    for row in rows:
        if row["source"] != "ziv" or "taiko" not in row["games"] or row["country"] == "China":
            continue
        match = re.fullmatch(r"https://zenius-i-vanisher\.com/v5\.2/arcade\.php\?id=(\d+)", row["source_url"])
        name, address, region = _text(row["name"], 120), _text(row["address"], 240), _text(row["country"], 60)
        lat, lon = float(row["lat"]), float(row["lng"])
        if not (match and name and address and region and row["coord_system"] == "wgs84"
                and -90 <= lat <= 90 and -180 <= lon <= 180 and (lat or lon)):
            continue
        if row.get("enriched_at"):
            dates.append(date.fromisoformat(row["enriched_at"]))
        quantity = 0
        if row.get("count_evidence", {}).get("taiko") == "ziv_comment":
            quantity = int(row["game_counts"]["taiko"])
        version = "/".join(v for k, v in VERSIONS.items() if row.get("cab_models", {}).get(k))
        price = _text(row.get("machine_prices", {}).get("taiko"), 120)
        sid = int(match[1])
        shops[sid] = CityShopEntry(
            shop_id=sid, name=name, address=address, longitude=f"{lon:.6f}", latitude=f"{lat:.6f}",
            region=region, quantity=quantity, coin=0, version=version, machine_comment=price,
            transport="", open_hours="", shop_comment="",
        )
    if not shops or not dates:
        raise ValueError("missing international listings")
    return CityShopQueryResult(WORLD, len(shops), len(shops), tuple(shops.values()), False,
                               source_date=max(dates).isoformat())


async def download() -> bytearray:
    data = bytearray()
    async with httpx.AsyncClient(timeout=60, proxy=os.getenv("TAIKO_ARCADE_PROXY") or None) as client:
        async with client.stream("GET", URL) as response:
            response.raise_for_status()
            async for chunk in response.aiter_bytes():
                data.extend(chunk)
                if len(data) > 40 * 1024 * 1024:
                    raise ValueError("unexpected Arcade-Maps download size")
    return data


async def refresh() -> int:
    current = arcade_map._world_snapshot()
    previous = current[1] if current and current[1].source_date else None
    if previous and time.time() - current[0] < REFRESH_SECONDS:
        return REFRESH_SECONDS - int(time.time() - current[0])
    data = await asyncio.wait_for(download(), timeout=900)
    result = await asyncio.to_thread(parse_snapshot, data)
    regions = {s.region for s in result.shops}
    if (not {"Hong Kong", "Taiwan", "Macau", "Japan", "USA"} <= regions or len(result.shops) < 400
            or previous and (result.source_date < previous.source_date
                             or len(result.shops) < len(previous.shops) * 0.75)):
        raise ValueError("incomplete or older Arcade-Maps snapshot")
    arcade_map._write_city_disk_cache(WORLD.city_code, result)
    saved = arcade_map._world_snapshot()
    if not saved or saved[1] != result or (current and saved[0] <= current[0]):
        raise RuntimeError("international snapshot publication failed")
    log.info("Arcade-Maps %s published %s Taiko venues", result.source_date, len(result.shops))
    return REFRESH_SECONDS


async def _worker():
    while True:
        try:
            delay = await refresh()
        except Exception as exc:
            log.warning("Arcade-Maps sync failed (%s), retaining cache", type(exc).__name__)
            delay = 1800
        await asyncio.sleep(max(delay, 60))


def install(driver):
    task = None

    @driver.on_startup
    async def start():
        nonlocal task
        task = asyncio.create_task(_worker(), name="arcade-maps-refresh")

    @driver.on_shutdown
    async def stop():
        if task:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
