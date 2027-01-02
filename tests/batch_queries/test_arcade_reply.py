import asyncio
from dataclasses import replace
from types import SimpleNamespace

import pytest

from taiko_bot.runtime.player.arcade_reply import (
    CITY_ARCADE_QUERY_REGEX, MAX_REPLY_CHARS, CityEntry, CityShopEntry,
    CityShopQueryResult, format_taiko_city_shop_reply,
)


def sample(count=86):
    shops = tuple(
        CityShopEntry(i, f"Game店{i}号", "浦东新区" if i % 2 else "徐汇区", "",
                      "", "", 1, 4, "国服", "", "测试备注", "")
        for i in range(1, count + 1)
    )
    return CityShopQueryResult(CityEntry("1", "上海市", "1"), count, count, shops, False)


@pytest.mark.parametrize("command, keyword, page", [
    ("上海哪有鼓", None, None),
    ("上海哪里有鼓？", None, None),
    ("上海哪有鼓 2", None, "2"),
    ("/上海哪有鼓 第2页", None, "2"),
    ("上海哪有鼓 浦东", "浦东", None),
    ("上海哪有鼓 浦东 2？", "浦东", "2"),
])
def test_command(command, keyword, page):
    match = CITY_ARCADE_QUERY_REGEX.fullmatch(command)
    assert match.groups() == ("上海", keyword, page)


def test_large_city_pages_are_complete_and_bounded():
    result = sample()
    pages = [format_taiko_city_shop_reply(result, page=i) for i in range(1, 23)]
    assert "第 1/22 页" in pages[0] and "上海市哪有鼓 2" in pages[0]
    assert "下一页" not in pages[-1]
    assert all(len(text) <= MAX_REPLY_CHARS and text.count("Game店") <= 4 for text in pages)
    assert all(sum(shop.name in text for text in pages) == 1 for shop in result.shops)
    for page in (0, 23):
        assert "共 22 页" in format_taiko_city_shop_reply(result, page=page)


def test_filter_before_paging_and_preserve_cache_notice():
    result = replace(sample(10), fallback_epoch=1_700_000_000)
    first = format_taiko_city_shop_reply(result, keyword="浦东")
    assert "5 家" in first and "上海市哪有鼓 浦东 2" in first and "缓存" in first
    assert "徐汇" not in first
    assert "5. Game店9号" in format_taiko_city_shop_reply(result, keyword="浦东", page=2)
    assert "Game店4号" in format_taiko_city_shop_reply(result, keyword="game店4")
    assert "没有匹配" in format_taiko_city_shop_reply(result, keyword="不存在")
    assert len(result.shops) == 10


@pytest.mark.parametrize("count", [4, 10])
def test_long_fields_do_not_crowd_out_later_shops_or_hint(count):
    result = sample(count)
    shops = tuple(replace(shop, address="超长地址" * 300, machine_comment="备注" * 500)
                  for shop in result.shops)
    text = format_taiko_city_shop_reply(replace(result, shops=shops, pagination_broken=True,
                                                fallback_epoch=1_700_000_000), keyword="Game")
    assert len(text) <= MAX_REPLY_CHARS
    assert "Game店4号" in text and "缓存" in text
    assert ("上海市哪有鼓 Game 2" in text) == (count > 4)


@pytest.mark.parametrize("qq, forwarded, command, expected", [
    (True, False, "上海哪有鼓", ["text"]),
    (False, True, "上海哪有鼓", ["forward"]),
    (False, False, "上海哪有鼓", ["text"]),
    (False, True, "上海哪有鼓 2", ["text"]),
    (False, True, "上海哪有鼓 浦东", ["text"]),
])
def test_one_delivery_per_query(monkeypatch, qq, forwarded, command, expected):
    import nonebot
    try:
        nonebot.get_driver()
    except ValueError:
        nonebot.init(driver="~none", log_level="ERROR", taiko_song_profile="center")
    from taiko_bot.runtime.player.center import query_cluster as queries

    sent = []

    async def query(city):
        assert city == "上海"
        return sample()

    async def forward(matcher, bot, event, nodes):
        assert len(nodes) == 87
        if not forwarded:
            raise RuntimeError("forward unavailable")
        sent.append("forward")
        return True

    async def reply(matcher, event, text):
        assert len(text) <= MAX_REPLY_CHARS and text.count("Game店") == 4
        assert ("5. Game店5号" in text) == command.endswith(" 2")
        if command.endswith("浦东"):
            assert "徐汇" not in text
        sent.append("text")

    monkeypatch.setattr(queries, "query_taiko_shops_by_city", query)
    monkeypatch.setattr(queries, "extract_plain_text", lambda event: command)
    monkeypatch.setattr(queries, "is_qq_official_event", lambda event: qq)
    monkeypatch.setattr(queries, "send_onebot_forward_messages", forward)
    monkeypatch.setattr(queries, "_finish_text_reply", reply)
    event = SimpleNamespace(get_message=lambda: [])
    asyncio.run(queries.city_arcade_query_handle(SimpleNamespace(self_id=1), event))
    assert sent == expected


def test_traditional_keywords_match_both_scripts_without_rewriting_results():
    result = sample(2)
    shops = (replace(result.shops[0], name="樂園", address="广东省广州市天河区"),
             replace(result.shops[1], name="万达广场", address="廣東省深圳市"))
    result = replace(result, shops=shops)
    for key in ("乐园", "廣州市", "天河區"):
        reply = format_taiko_city_shop_reply(result, keyword=key)
        assert "樂園" in reply and "广东省广州市" in reply and "万达广场" not in reply
    reply = format_taiko_city_shop_reply(result, keyword="萬達")
    assert "万达广场" in reply and "廣東省深圳市" in reply and "樂園" not in reply
