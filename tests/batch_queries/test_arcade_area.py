"""District lookup must narrow a city without changing its cache."""
import asyncio
from dataclasses import replace
import json
import time

import httpx
import pytest

from taiko_bot.runtime.player import arcade_area as area
from taiko_bot.runtime.player.arcade_reply import CityEntry, CityShopEntry, CityShopQueryResult
from taiko_bot.runtime.player.center import arcade_map as center
from taiko_bot.runtime.player.client import arcade_map as client


SHANGHAI = CityEntry("31", "上海市", "31")
WUXI = CityEntry("32", "无锡市", "32")
CITIES = (SHANGHAI, WUXI, CityEntry("33", "南京市", "32"), CityEntry("34", "福州市", "35"))
ROWS = [
    {"address": f"上海市浦东新区测试路{i}号", "shop_id": i} for i in range(1, 6)
] + [
    {"address": "上海市徐汇区浦东路", "shop_id": 6},
    {"address": "江苏省无锡市江阴市测试路", "shop_id": 0},
    {"address": "江苏省无锡市滨湖区江阴路", "shop_id": 0},
    {"address": "江苏省南京市鼓楼区测试路"},
    {"address": "福建省福州市鼓楼区测试路"},
]


def result(city, rows):
    shops = tuple(CityShopEntry(row["shop_id"], f"店铺{i}", row["address"], "", "", "",
                                1, 2, "国服", "", "", "") for i, row in enumerate(rows))
    return CityShopQueryResult(city, len(rows), len(rows), shops, False)


@pytest.fixture(params=[center, client])
def maps(request, tmp_path, monkeypatch):
    module = request.param
    monkeypatch.setattr(module, "_load_city_entries", lambda: CITIES)
    module._build_city_alias_index.cache_clear()
    monkeypatch.setattr(module, "_CITY_QUERY_CACHE", {})
    monkeypatch.setattr(module, "MAP_DISK_CACHE_DIR", tmp_path / "cities")
    path = tmp_path / "national.json"
    monkeypatch.setattr(module, "TAK_MAP_CACHE_PATH", path)
    monkeypatch.setattr(module, "_TAK_MAP_SNAPSHOT_CACHE", None, raising=False)
    path.write_text(json.dumps({"schema_version": 1, "fetched_at_epoch": int(time.time()), "taklist": ROWS}))
    sh = result(SHANGHAI, ROWS[:6])
    sh = replace(sh, shops=(replace(sh.shops[0], address="测试路1号"), *sh.shops[1:]))
    module._write_city_disk_cache("31", sh)
    module._write_city_disk_cache("32", result(WUXI, ROWS[6:8]))
    yield module
    module._build_city_alias_index.cache_clear()


def test_district_queries_preserve_city_cache_and_page_command(maps):
    def query(location):
        return asyncio.run(maps.query_taiko_shops_by_city(location))

    for name in ("浦东", "浦东新区", "上海浦东", "上海市浦东新区"):
        response = query(name)
        assert [s.shop_id for s in response.shops] == [1, 2, 3, 4, 5]
        assert f"{name}哪有鼓 2" in maps.format_taiko_city_shop_reply(response)
        assert "5. 店铺4" in maps.format_taiko_city_shop_reply(response, page=2)
        assert f"{name}哪有鼓" in maps.format_taiko_city_shop_summary(response)
    for name in ("江阴", "江阴市", "无锡江阴"):
        response = query(name)
        assert [s.address for s in response.shops] == ["江苏省无锡市江阴市测试路"]
    assert len(query("上海").shops) == 6
    assert len(query("无锡").shops) == 2
    assert len(maps._load_city_disk_cache("31")[1].shops) == 6


def test_distinguishes_names_and_rejects_unrelated_streets(maps):
    with pytest.raises(ValueError, match="南京市鼓楼区哪有鼓.*福州市鼓楼区哪有鼓"):
        asyncio.run(maps.query_taiko_shops_by_city("鼓楼"))
    assert area.find_district("南京鼓楼", ROWS, maps._build_city_alias_index()).city.name == "南京市"
    with pytest.raises(area.UnknownPlace):
        asyncio.run(maps.query_taiko_shops_by_city("上海市测试路"))


def test_cold_national_snapshot(maps, monkeypatch):
    maps.TAK_MAP_CACHE_PATH.unlink()
    if maps is center:
        def respond(request):
            assert request.url.path == "/taiko"
            return httpx.Response(200, json={"component": "Map/TakMap", "props": {"taklist": [dict(row, store_name="测试店") for row in ROWS]}})

        async def login(*args):
            pass

        monkeypatch.setattr(center, "_map_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(respond)))
        monkeypatch.setattr(center, "_load_bemanicn_credentials", lambda: ("test", "fixture"))
        monkeypatch.setattr(center, "open_map_session", login)
        assert len(asyncio.run(center.query_taiko_shops_by_city("江阴")).shops) == 1
        assert center._load_tak_map_snapshot_disk()[1]
        return


    client._city_disk_cache_path("32").unlink()
    calls = []

    def fetch():
        calls.append(1)
        now = int(time.time())
        return {"taklistSnapshot": {"schema_version": 1, "fetched_at_epoch": now, "taklist": ROWS},
                "citySnapshots": [{"schema_version": 3, "cached_at_epoch": now,
                                   "result": client._serialize_city_shop_query_result(result(WUXI, ROWS[6:8]))}]}
    monkeypatch.setattr(client, "fetch_arcade_snapshot", fetch)
    monkeypatch.setattr(client, "_LAST_SYNC_STATE", None)
    assert len(asyncio.run(client.query_taiko_shops_by_city("江阴")).shops) == 1
    assert calls == [1]


def test_traditional_district_names_preserve_search_label_and_shop_address(maps):
    for label in ("浦東", "上海浦東新區", "上海市浦东新區"):
        result = asyncio.run(maps.query_taiko_shops_by_city(label))
        assert [s.shop_id for s in result.shops] == [1, 2, 3, 4, 5]
        assert f"{label}哪有鼓 2" in maps.format_taiko_city_shop_reply(result)
        assert result.shops[1].address == "上海市浦东新区测试路2号"
    assert asyncio.run(maps.query_taiko_shops_by_city("無錫")).city == WUXI
    with pytest.raises(ValueError, match="南京市鼓楼区哪有鼓.*福州市鼓楼区哪有鼓"):
        asyncio.run(maps.query_taiko_shops_by_city("鼓樓區"))


def test_traditional_unlinked_address_keeps_its_original_key():
    row = {"address": "江蘇省無錫市濱湖區測試路", "shop_id": 0}
    district = area.find_district("无锡滨湖", [row], {"无锡市": (WUXI,)})
    assert district.select(result(WUXI, [row])).shops[0].address == row["address"]


@pytest.mark.parametrize("simplified, traditional", [
    ("广州市", "廣州"), ("沈阳市", "瀋陽"), ("厦门市", "廈門市"),
    ("烟台市", "煙臺"), ("龙岩市", "龍巖"), ("乌鲁木齐市", "烏魯木齊"),
    ("延边朝鲜族自治州", "延邊"),
])
def test_traditional_city_alias(simplified, traditional):
    city = CityEntry("1", simplified, "1")
    aliases = {name: (city,) for name in area.city_alias_candidates(simplified)}
    assert area.resolve_city(traditional, aliases, (city,)) == city
