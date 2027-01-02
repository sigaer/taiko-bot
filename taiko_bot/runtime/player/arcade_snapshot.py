"""Shared city snapshot codec for the center and Viewer clients."""
import re
from typing import Any

from .arcade_reply import CityEntry, CityShopEntry, CityShopQueryResult


def _collapse_text(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "").strip())


def _serialize_city_entry(entry: CityEntry) -> dict[str, Any]:
    return {
        "city_code": entry.city_code,
        "name": entry.name,
        "province_code": entry.province_code,
        "name_pinyin": entry.name_pinyin,
    }


def _deserialize_city_entry(payload: dict[str, Any]) -> CityEntry:
    return CityEntry(
        city_code=_collapse_text(payload.get("city_code")),
        name=_collapse_text(payload.get("name")),
        province_code=_collapse_text(payload.get("province_code")),
        name_pinyin=_collapse_text(payload.get("name_pinyin")),
    )


def _serialize_city_shop_entry(entry: CityShopEntry) -> dict[str, Any]:
    return {
        "shop_id": entry.shop_id,
        "name": entry.name,
        "address": entry.address,
        "transport": entry.transport,
        "longitude": entry.longitude,
        "latitude": entry.latitude,
        "quantity": entry.quantity,
        "coin": entry.coin,
        "version": entry.version,
        "open_hours": entry.open_hours,
        "machine_comment": entry.machine_comment,
        "shop_comment": entry.shop_comment,
        **({"region": entry.region} if entry.region else {}),
    }


def _deserialize_city_shop_entry(payload: dict[str, Any]) -> CityShopEntry:
    return CityShopEntry(
        shop_id=int(payload.get("shop_id") or 0),
        name=_collapse_text(payload.get("name")),
        address=_collapse_text(payload.get("address")),
        transport=_collapse_text(payload.get("transport")),
        longitude=_collapse_text(payload.get("longitude")),
        latitude=_collapse_text(payload.get("latitude")),
        quantity=int(payload.get("quantity") or 0),
        coin=int(payload.get("coin") or 0),
        version=_collapse_text(payload.get("version")),
        open_hours=_collapse_text(payload.get("open_hours")),
        machine_comment=_collapse_text(payload.get("machine_comment")),
        shop_comment=_collapse_text(payload.get("shop_comment")),
        region=_collapse_text(payload.get("region")),
    )


def _serialize_city_shop_query_result(result: CityShopQueryResult) -> dict[str, Any]:
    return {
        "city": _serialize_city_entry(result.city),
        "total_arcade_records": result.total_arcade_records,
        "returned_arcade_records": result.returned_arcade_records,
        "shops": [_serialize_city_shop_entry(shop) for shop in result.shops],
        "pagination_broken": result.pagination_broken,
        **({"source_date": result.source_date} if result.source_date else {}),
    }


def _deserialize_city_shop_query_result(payload: dict[str, Any]) -> CityShopQueryResult:
    city = payload.get("city") or {}
    shops = payload.get("shops") or []
    return CityShopQueryResult(
        city=_deserialize_city_entry(city),
        total_arcade_records=int(payload.get("total_arcade_records") or 0),
        returned_arcade_records=int(payload.get("returned_arcade_records") or 0),
        shops=tuple(
            _deserialize_city_shop_entry(shop)
            for shop in shops
            if isinstance(shop, dict)
        ),
        pagination_broken=bool(payload.get("pagination_broken")),
        source_date=_collapse_text(payload.get("source_date")),
    )
