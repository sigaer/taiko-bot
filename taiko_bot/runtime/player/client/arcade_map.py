from __future__ import annotations

import asyncio
import json
import threading
import re
import time
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Optional

from taiko_bot.settings import get_settings
from taiko_bot.viewer_client import fetch_arcade_snapshot

from ..arcade_area import UnknownPlace, city_alias_candidates, find_district, resolve_city
from ..arcade_snapshot import _deserialize_city_shop_query_result, _serialize_city_shop_query_result
from ..arcade_world import WORLD, world_query
from ..arcade_reply import (
    CityEntry,
    CityShopEntry,
    CityShopQueryResult,
    format_city_shop_forward_nickname,
    format_taiko_city_shop_entry,
    format_taiko_city_shop_reply,
    format_taiko_city_shop_summary,
)

BASE_PATH = get_settings().root_dir
CITY_DATA_PATH = BASE_PATH / "city.json"
MAP_DISK_CACHE_DIR = get_settings().runtime_data_dir / "arcade_map_cache"
TAK_MAP_CACHE_PATH = get_settings().runtime_data_dir / "arcade_map_taklist_cache.json"

MAP_CITY_CACHE_TTL_SECONDS = 300
MAP_DISK_CACHE_TTL_SECONDS = 72 * 3600
MAP_DISK_CACHE_SCHEMA_VERSION = 3
TAK_MAP_CACHE_SCHEMA_VERSION = 1
_CITY_QUERY_CACHE: Dict[str, tuple[float, "CityShopQueryResult"]] = {}
_LAST_SYNC_STATE: Optional[tuple[float, Dict[str, Any]]] = None


def _collapse_text(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "").strip())


@lru_cache(maxsize=1)
def _load_city_entries() -> tuple[CityEntry, ...]:
    with CITY_DATA_PATH.open("r", encoding="utf-8") as f:
        payload = json.load(f)
    entries: list[CityEntry] = []
    for item in payload:
        if not isinstance(item, dict):
            continue
        city_code = _collapse_text(item.get("city_code"))
        name = _collapse_text(item.get("name"))
        province_code = _collapse_text(item.get("province_code"))
        if not city_code or not name:
            continue
        entries.append(
            CityEntry(
                city_code=city_code,
                name=name,
                province_code=province_code,
                name_pinyin=_collapse_text(item.get("name_pinyin")),
            )
        )
    return tuple(entries)


@lru_cache(maxsize=1)
def _build_city_alias_index() -> dict[str, tuple[CityEntry, ...]]:
    alias_index: dict[str, list[CityEntry]] = {}
    for entry in _load_city_entries():
        for alias in city_alias_candidates(entry.name):
            alias_index.setdefault(alias, []).append(entry)
    return {key: tuple(value) for key, value in alias_index.items()}


def resolve_city_entry(query: str) -> CityEntry:
    return resolve_city(query, _build_city_alias_index(), _load_city_entries())


def _city_disk_cache_path(city_code: str) -> Path:
    return MAP_DISK_CACHE_DIR / f"{city_code}.json"


def _load_city_disk_cache(city_code: str) -> Optional[tuple[int, CityShopQueryResult]]:
    cache_path = _city_disk_cache_path(city_code)
    if not cache_path.exists():
        return None
    try:
        payload = json.loads(cache_path.read_text(encoding="utf-8"))
    except Exception:
        return None
    if payload.get("schema_version") != MAP_DISK_CACHE_SCHEMA_VERSION:
        return None
    cached_at_epoch = int(payload.get("cached_at_epoch") or 0)
    result_payload = payload.get("result")
    if not isinstance(result_payload, dict):
        return None
    try:
        result = _deserialize_city_shop_query_result(result_payload)
    except Exception:
        return None
    if result.city.city_code != city_code:
        return None
    return cached_at_epoch, result


def _write_city_disk_cache(
    city_code: str,
    result: CityShopQueryResult,
    *,
    cached_at_epoch: Optional[int] = None,
) -> None:
    cache_path = _city_disk_cache_path(city_code)
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": MAP_DISK_CACHE_SCHEMA_VERSION,
        "cached_at_epoch": int(cached_at_epoch if cached_at_epoch is not None else time.time()),
        "result": _serialize_city_shop_query_result(result),
    }
    temp_path = cache_path.with_suffix(".tmp")
    temp_path.write_text(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    temp_path.replace(cache_path)


def _is_disk_cache_fresh(
    cached_at_epoch: int,
    *,
    now_epoch: Optional[int] = None,
) -> bool:
    if cached_at_epoch <= 0:
        return False
    current_epoch = int(now_epoch if now_epoch is not None else time.time())
    if current_epoch <= cached_at_epoch:
        return True
    return current_epoch - cached_at_epoch < MAP_DISK_CACHE_TTL_SECONDS


_sync_lock = threading.Lock()


def sync_taiko_arcade_snapshot(*, force: bool = False) -> Dict[str, Any]:
    with _sync_lock:
        return _sync_snapshot(force=force)


def _sync_snapshot(
    *, force: bool = False
) -> Dict[str, Any]:
    global _LAST_SYNC_STATE
    now_monotonic = time.monotonic()
    if (
        not force
        and _LAST_SYNC_STATE is not None
        and now_monotonic - _LAST_SYNC_STATE[0] < MAP_CITY_CACHE_TTL_SECONDS
    ):
        return dict(_LAST_SYNC_STATE[1])

    snapshot = fetch_arcade_snapshot()
    city_snapshots = snapshot.get("citySnapshots") or []
    taklist_snapshot = snapshot.get("taklistSnapshot")
    if not isinstance(city_snapshots, list):
        raise RuntimeError("中心地图快照格式异常：citySnapshots 不是列表。")

    written_cities = 0
    for item in city_snapshots:
        if not isinstance(item, dict):
            continue
        if int(item.get("schema_version") or 0) != MAP_DISK_CACHE_SCHEMA_VERSION:
            continue
        result_payload = item.get("result")
        if not isinstance(result_payload, dict):
            continue
        try:
            result = _deserialize_city_shop_query_result(result_payload)
        except Exception:
            continue
        if not result.city.city_code:
            continue
        _write_city_disk_cache(
            result.city.city_code,
            result,
            cached_at_epoch=int(item.get("cached_at_epoch") or time.time()),
        )
        _CITY_QUERY_CACHE.pop(result.city.city_code, None)
        written_cities += 1

    if isinstance(taklist_snapshot, dict) and taklist_snapshot:
        TAK_MAP_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        temp_path = TAK_MAP_CACHE_PATH.with_suffix(".tmp")
        temp_path.write_text(
            json.dumps(taklist_snapshot, ensure_ascii=False, separators=(",", ":")),
            encoding="utf-8",
        )
        temp_path.replace(TAK_MAP_CACHE_PATH)

    summary = {
        "ok": True,
        "writtenCities": written_cities,
        "hasTaklistSnapshot": isinstance(taklist_snapshot, dict) and bool(taklist_snapshot),
        "generatedAt": snapshot.get("generatedAt") or "",
    }
    _LAST_SYNC_STATE = (now_monotonic, summary)
    return dict(summary)


def _district_rows() -> list[dict]:
    def read():
        try:
            return json.loads(TAK_MAP_CACHE_PATH.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    snapshot = read()
    if not _is_disk_cache_fresh(int(snapshot.get("fetched_at_epoch") or 0)):
        try:
            sync_taiko_arcade_snapshot()
            snapshot = read()
        except Exception:
            if not snapshot:
                raise RuntimeError("同步本机地图缓存失败，请稍后再试。") from None
    return snapshot.get("taklist") or []


def _world_snapshot():
    cached = _load_city_disk_cache(WORLD.city_code)
    if not cached or not cached[1].source_date or not _is_disk_cache_fresh(cached[0]):
        try:
            sync_taiko_arcade_snapshot()
        except Exception:
            return cached
        return _load_city_disk_cache(WORLD.city_code) or cached
    return cached


async def query_taiko_shops_by_city(city_name: str) -> CityShopQueryResult:
    international = await asyncio.to_thread(world_query, city_name, _world_snapshot)
    if international is not None:
        return international
    try:
        city = resolve_city_entry(city_name)
    except UnknownPlace:
        district = find_district(city_name, _district_rows(), _build_city_alias_index())
        if district is None:
            raise
        return district.select(await _query_city(district.city))
    if city.city_code == WORLD.city_code:
        raise ValueError("请指定国家、地区或城市，例如「新加坡哪有鼓」或「东京哪有鼓」。")
    return await _query_city(city)


async def _query_city(city: CityEntry) -> CityShopQueryResult:
    cache_key = city.city_code
    now_monotonic = time.monotonic()
    cached = _CITY_QUERY_CACHE.get(cache_key)
    if cached and now_monotonic - cached[0] < MAP_CITY_CACHE_TTL_SECONDS:
        return cached[1]

    disk_cached = _load_city_disk_cache(cache_key)
    if disk_cached is not None:
        cached_at_epoch, cached_result = disk_cached
        if _is_disk_cache_fresh(cached_at_epoch):
            _CITY_QUERY_CACHE[cache_key] = (now_monotonic, cached_result)
            return cached_result

    sync_error: Optional[Exception] = None
    try:
        sync_taiko_arcade_snapshot(force=True)
    except Exception as exc:
        sync_error = exc

    disk_cached = _load_city_disk_cache(cache_key)
    if disk_cached is not None:
        _cached_at_epoch, cached_result = disk_cached
        _CITY_QUERY_CACHE[cache_key] = (now_monotonic, cached_result)
        return cached_result

    if sync_error is not None:
        raise RuntimeError(f"同步本机地图缓存失败：{sync_error}") from sync_error
    raise RuntimeError(f"{city.name} 暂时没有查到太鼓店铺信息。")


def _parse_float_coordinate(
    value: str,
    *,
    minimum: float,
    maximum: float,
) -> Optional[float]:
    try:
        parsed = float(value)
    except Exception:
        return None
    if parsed < minimum or parsed > maximum:
        return None
    return parsed


def build_tencent_map_location_json(shop: CityShopEntry) -> Optional[str]:
    latitude_text = _collapse_text(shop.latitude)
    longitude_text = _collapse_text(shop.longitude)
    if (
        _parse_float_coordinate(latitude_text, minimum=-90.0, maximum=90.0) is None
        or _parse_float_coordinate(longitude_text, minimum=-180.0, maximum=180.0)
        is None
    ):
        return None

    name = _collapse_text(shop.name) or "店铺位置"
    address = _collapse_text(shop.address) or name
    payload = {
        "app": "com.tencent.map",
        "desc": "地图",
        "view": "LocationShare",
        "ver": "0.0.0.1",
        "prompt": "[应用]地图",
        "from": 1,
        "meta": {
            "Location.Search": {
                "id": "",
                "name": name,
                "address": address,
                "lat": latitude_text,
                "lng": longitude_text,
                "from": "plusPanel",
            }
        },
        "config": {"forward": 1, "autosize": 1, "type": "card"},
    }
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
