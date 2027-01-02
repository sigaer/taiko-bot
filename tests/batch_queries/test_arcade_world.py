"""International queries use a single validated map, including offline clients."""
import asyncio
import json
import time

import httpx
import pytest

from taiko_bot.runtime.player.arcade_reply import (
    CITY_ARCADE_QUERY_REGEX, format_taiko_city_shop_entry, format_taiko_city_shop_reply,
)
from taiko_bot.runtime.player.arcade_world import world_query
from taiko_bot.runtime.player.center import arcade_map as center, arcade_refresh
from taiko_bot.runtime.player.client import arcade_map as client


def venue(i, region, address):
    return dict(source="ziv", name=f"Shop {i}", country=region, address=address, lat=22, lng=114,
                source_url=f"https://zenius-i-vanisher.com/v5.2/arcade.php?id={i}",
                games=["taiko"], coord_system="wgs84", cab_models={"taiko_asia": 1},
                machine_prices={"taiko": "$5"}, game_counts={"taiko": 2},
                count_evidence={"taiko": "ziv_comment" if i == 2 else "ziv_listed"}, enriched_at="2026-12-29")


@pytest.fixture
def sample():
    rows = [venue(i, *pair) for i, pair in enumerate([
        ("China", "香港东路"), ("Hong Kong", "Mong Kok, Kowloon"), ("Macau", "Macau"),
        ("Taiwan", "Wanhua Taipei, 108, Wanhua"), ("Taiwan", "New Taipei City, 220, Banqiao"),
        ("Japan", "Nakano City Tokyo, Nakano City"), ("United Kingdom", "London, London"),
        ("United Kingdom", "London Road, Bristol"), ("USA", "New York, New York"),
        ("Japan", "Tokyo, Shinjuku"), ("USA", "California, Anaheim"),
    ])]
    rows.extend([dict(rows[1]), dict(rows[2], games=["ddr"], name="unrelated")])
    return arcade_refresh.parse_snapshot(json.dumps(rows).encode())


@pytest.mark.parametrize("name, ids", [
    ("香港", [1]), ("Hong Kong", [1]), ("香港旺角", [1]), ("澳門", [2]), ("Macao", [2]),
    ("台灣", [3, 4]), ("臺北市", [3]), ("台湾新北", [4]), ("Taipei", [3]),
    ("日本東京", [5, 9]), ("tokyo", [5, 9]), ("伦敦", [6]), ("New York", [8]), ("Anaheim", [10]),
])
def test_regions(sample, name, ids):
    result = world_query(name, lambda: (int(time.time()), sample))
    assert [s.shop_id for s in result.shops] == ids
    assert result.area_name == name
    assert "ZIv" in format_taiko_city_shop_reply(result)


def test_fields_and_fallback(sample):
    assert len(sample.shops) == 10
    assert sample.shops[0].quantity == 0
    assert sample.shops[1].quantity == 2
    assert "亚版虹鼓" in format_taiko_city_shop_entry(1, sample.shops[0])
    assert "maps/search/?api=1&query=22.000000,114.000000" in format_taiko_city_shop_entry(1, sample.shops[0])
    assert world_query("上海", lambda: pytest.fail("mainland tried ZIv")) is None
    assert CITY_ARCADE_QUERY_REGEX.fullmatch("澳門哪裡有鼓 第2頁")["page"] == "2"
    with pytest.raises(RuntimeError, match="同步"):
        world_query("香港", lambda: None)


def test_center_to_client_and_stale_query(sample, monkeypatch, tmp_path):
    monkeypatch.setattr(center, "MAP_DISK_CACHE_DIR", tmp_path / "center")
    monkeypatch.setattr(client, "MAP_DISK_CACHE_DIR", tmp_path / "client")
    monkeypatch.setattr(client, "_LAST_SYNC_STATE", None)
    center._write_city_disk_cache("0", sample, cached_at_epoch=123)
    record = json.loads(center._city_disk_cache_path("0").read_bytes())
    monkeypatch.setattr(client, "fetch_arcade_snapshot", lambda: {"citySnapshots": [record]})
    expected = asyncio.run(center.query_taiko_shops_by_city("香港"))
    assert asyncio.run(client.query_taiko_shops_by_city("香港")) == expected
    monkeypatch.setattr(client, "_LAST_SYNC_STATE", None)

    def offline():
        raise RuntimeError("offline")

    monkeypatch.setattr(client, "fetch_arcade_snapshot", offline)
    result = asyncio.run(client.query_taiko_shops_by_city("澳门"))
    text = format_taiko_city_shop_reply(result, keyword="Shop")
    assert "缓存" in text and "$5" in text and "2台" in text


def test_rejected_refresh_keeps_previous(sample, tmp_path, monkeypatch):
    monkeypatch.setattr(center, "MAP_DISK_CACHE_DIR", tmp_path)
    center._write_city_disk_cache("0", sample, cached_at_epoch=123)

    async def blocked():
        raise httpx.HTTPStatusError("403", request=None, response=None)

    async def partial():
        return json.dumps([venue(1, "Hong Kong", "Kowloon")]).encode()

    for download, error in [(blocked, httpx.HTTPStatusError), (partial, ValueError)]:
        monkeypatch.setattr(arcade_refresh, "download", download)
        with pytest.raises(error):
            asyncio.run(arcade_refresh.refresh())
        assert center._world_snapshot() == (123, sample)


def test_publish_once_per_day(tmp_path, monkeypatch):
    monkeypatch.setattr(center, "MAP_DISK_CACHE_DIR", tmp_path)
    regions = ["Taiwan", "Macau", "Hong Kong", "Japan", "USA"]

    async def download():
        rows = [venue(i, regions[i % 5], "street") for i in range(410)]
        # A price truncated exactly on a space must survive the snapshot codec.
        rows[0]["machine_prices"]["taiko"] = "x" * 119 + " extra"
        return json.dumps(rows).encode()

    monkeypatch.setattr(arcade_refresh, "download", download)
    asyncio.run(arcade_refresh.refresh())
    assert len(center._world_snapshot()[1].shops) == 410
    monkeypatch.setattr(arcade_refresh, "download", lambda: pytest.fail("unnecessary fetch"))
    assert asyncio.run(arcade_refresh.refresh()) > 0
