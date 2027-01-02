"""Resolve a district against the addresses in the existing arcade snapshot."""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace
import re

from .arcade_text import simplify
from .arcade_reply import CityEntry, CityShopQueryResult

_PROVINCE = re.compile(r"^(?:[\u4e00-\u9fff]{2,3}省|(?:内蒙古|广西壮族|宁夏回族|新疆维吾尔|西藏)自治区)")
_DISTRICT = re.compile(r"^[\u4e00-\u9fff]{1,12}?(?:新区|区|县|旗|市(?!场|区))")
CityAliases = dict[str, tuple[CityEntry, ...]]


class UnknownPlace(ValueError):
    """A query that did not match a city and may name a district."""


CITY_SUFFIXES = (
    "特别行政区",
    "自治州",
    "自治县",
    "自治旗",
    "地区",
    "郊县",
    "城区",
    "盟",
    "市",
    "县",
)


def normalize_city_query(value: str) -> str:
    return re.sub(r"[\s·•．.·()（）]+", "", simplify(str(value or "").strip()))


def city_alias_candidates(name: str) -> set[str]:
    text = normalize_city_query(name)
    aliases = {text}
    working = text
    for suffix in CITY_SUFFIXES:
        if working.endswith(suffix):
            working = working[: -len(suffix)]
            if working:
                aliases.add(working)
    if "自治" in text:
        prefix = text.split("自治", 1)[0]
        prefix = re.sub(r"(?:[\u4e00-\u9fa5]{1,4}族)+$", "", prefix)
        if prefix:
            aliases.add(prefix)
    return {alias for alias in aliases if alias}


def resolve_city(query: str, alias_index: CityAliases, entries: tuple[CityEntry, ...]) -> CityEntry:
    normalized = normalize_city_query(query)
    if not normalized:
        raise ValueError("地名不能为空，请直接发送“鞍山哪有鼓”或“浦东哪有鼓”。")

    exact_matches = alias_index.get(normalized)
    if exact_matches:
        if len(exact_matches) == 1:
            return exact_matches[0]
        names = "、".join(entry.name for entry in exact_matches)
        raise ValueError(f"“{query}”可能指：{names}，请说得更完整一些。")

    # A city at the start of 上海市浦东新区 must not swallow its district.
    partial_matches: list[CityEntry] = []
    for entry in entries:
        entry_name = normalize_city_query(entry.name)
        if normalized in entry_name or normalized.endswith(entry_name):
            partial_matches.append(entry)
    unique_partial = {entry.city_code: entry for entry in partial_matches}
    if len(unique_partial) == 1:
        return next(iter(unique_partial.values()))
    if len(unique_partial) > 1:
        names = "、".join(entry.name for entry in unique_partial.values())
        raise ValueError(f"“{query}”可能指：{names}，请说得更完整一些。")

    suggestions: list[str] = []
    for entry in entries:
        entry_name = normalize_city_query(entry.name)
        if normalized[0] in entry_name:
            suggestions.append(entry.name)
        if len(suggestions) >= 4:
            break
    suggestion_text = f" 你可以试试：{'、'.join(suggestions)}。" if suggestions else ""
    raise UnknownPlace(f"没识别出“{query}”是哪个城市或区县。{suggestion_text}".strip())


@dataclass(frozen=True)
class District:
    city: CityEntry
    label: str
    addresses: frozenset[str]
    shop_ids: frozenset[int]

    def select(self, result: CityShopQueryResult) -> CityShopQueryResult:
        # Map details sometimes omit the district. Match linked shops by ID
        # and unlinked shops by their original address, never by a shop name.
        shops = tuple(shop for shop in result.shops
                      if shop.shop_id in self.shop_ids or shop.address in self.addresses)
        return replace(result, area_name=self.label, shops=shops,
                       total_arcade_records=len(shops), returned_arcade_records=len(shops))


def _parts(address: str, aliases: CityAliases) -> tuple[CityEntry, str] | None:
    text = _PROVINCE.sub("", re.sub(r"\s+", "", simplify(address)))
    # Read only the administrative prefix, not road names or mall names.
    for length in range(min(len(text), 16), 1, -1):
        cities = aliases.get(text[:length])
        if not cities:
            continue
        rest = text[length:]
        if len(cities) > 1 and rest.startswith("市"):
            rest = rest[1:]
        match = _DISTRICT.match(rest)
        if not match:
            return None
        district = match[0]
        if "街道" in district or district.endswith("社区"):
            return None
        if len(cities) > 1:
            # The catalog splits 重庆 into 城区 and 郊县.
            suffix = "郊县" if district.endswith("县") else "城区"
            cities = tuple(c for c in cities if c.name.endswith(suffix))
        if len(cities) == 1:
            return cities[0], district
    return None


def _district_names(name: str) -> set[str]:
    names = {name, name[:-1]}
    if name.endswith("新区") and len(name) >= 4:
        names.update((name[:-2], name[:-2] + "区"))
    return names


def find_district(query: str, rows: Iterable[dict], aliases: CityAliases) -> District | None:
    label = re.sub(r"\s+", "", query)
    if len(label) < 2:
        return None
    key = simplify(label)
    matches: dict[tuple[CityEntry, str], list[tuple[str, int]]] = {}
    for row in rows:
        address = row.get("address") or (row.get("shop") or {}).get("address") or ""
        parts = _parts(address, aliases)
        if not parts:
            continue
        city, district = parts
        names = _district_names(district)
        prefixes = city_alias_candidates(city.name) | {""}
        if any(key.removeprefix(prefix) in names for prefix in prefixes):
            matches.setdefault(parts, []).append((address, int(row.get("shop_id") or 0)))
    if not matches:
        return None
    if len(matches) > 1:
        examples = "、".join(f"「{city.name}{name}哪有鼓」" for city, name in list(matches)[:4])
        raise ValueError(f"有多个地方叫「{label}」，请带上城市名，例如{examples}。")
    (city, _), shops = next(iter(matches.items()))
    return District(city, label, frozenset(address for address, _ in shops),
                    frozenset(shop_id for _, shop_id in shops if shop_id > 0))
