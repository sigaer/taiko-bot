"""太鼓技术吸取 on the official QQ bot: real matcher, router and adapter payloads, fake storage."""
import asyncio
from copy import deepcopy
from datetime import timedelta
from io import BytesIO
import json
from types import SimpleNamespace

import nonebot
import pytest
from PIL import Image

nonebot.init(driver="~none", log_level="ERROR", taiko_song_profile="center")

from nonebot.adapters.qq import Bot, MessageSegment  # noqa: E402
from nonebot.adapters.qq.config import BotInfo  # noqa: E402
from nonebot.adapters.qq.models.payload import Dispatch  # noqa: E402
from nonebot.exception import FinishedException  # noqa: E402

from taiko_bot.runtime.community.center import absorb, compat  # noqa: E402
from taiko_bot.runtime.qq_adapter import Adapter  # noqa: E402

GROUP = "G" * 32


def person(openid, name="", card="", role="member", bot=False):
    data = dict(id=openid, member_openid=openid, member_role=role, bot=bot, username=name or openid)
    return data | ({"member_nickname": card} if card else {})


def message(text, author, mentions=None, kind="GROUP_MESSAGE_CREATE", group=GROUP):
    data = dict(id="m", content=text, timestamp="2026-12-22T00:00:00+08:00", author=author,
                group_id=group, group_openid=group)
    if mentions:
        data["mentions"] = [m | {"scope": "single", "is_you": m.get("is_you", False)} for m in mentions]
    return Adapter.payload_to_event(Dispatch(type=kind, id="e", data=data))


@pytest.fixture
def store(monkeypatch, tmp_path):
    rows = {}

    def dump(group, period, payload):
        if rows.get("down"):
            raise ConnectionError
        rows[group, period] = json.loads(json.dumps(payload))

    def load(group, period):
        if rows.get("down"):
            raise ConnectionError
        return deepcopy(rows.get((group, period), {}))

    picture = BytesIO()
    Image.new("RGB", (640, 640), "red").save(picture, "JPEG")
    monkeypatch.setattr(absorb, "load_official", load)
    monkeypatch.setattr(absorb, "dump_official", dump)
    monkeypatch.setattr(absorb, "_groups", {})
    monkeypatch.setattr(absorb, "_flusher", None)
    monkeypatch.setattr(absorb, "_database", asyncio.Semaphore(2))
    monkeypatch.setattr(absorb, "cache_markdown_image_url", lambda image, prefix: "https://example.invalid/a.png")

    async def avatar(app_id, openid):
        return absorb._thumbnail(picture.getvalue())
    monkeypatch.setattr(absorb, "avatar", avatar)
    return rows


async def say(event):
    await absorb.remember(event)
    await asyncio.gather(*[t for t in absorb._tasks if t is not absorb._flusher])


async def send(event):
    """Return the Markdown the group would see, or None when it is not a command."""
    if not await absorb._is_command(event):
        return None
    sent = []

    class Matcher:
        async def finish(self, value):
            sent.append(value)
            raise FinishedException
    with pytest.raises(FinishedException):
        await absorb.handle_absorb(SimpleNamespace(self_id="1"), event, Matcher())
    value, = sent
    part = value["markdown"]
    return part[0].data["markdown"].content if part else value


def run(work):
    async def main():
        try:
            return await work
        finally:
            if absorb._flusher is not None:
                absorb._flusher.cancel()
    return asyncio.run(main())


def test_draw_uses_people_seen_talking_and_counts_the_day(store):
    async def work():
        await say(message("早", person("a", "甲", "群名片甲")))
        await say(message("机器人发言", person("robot", bot=True)))
        reply = await send(message("太鼓技术吸取", person("b", "乙")))
        assert '<qqbot-at-user id="b" />' in reply and "『群名片甲』" in reply and "https://example.invalid" in reply
        record = store[GROUP, absorb.today().isoformat()]
        assert record == {"out": {"b": 1}, "got": {"a": 1}}
        text = absorb.record_text(absorb.group_of(GROUP))
        assert "robot" not in text and "乙　今日吸取技术 1 次" in text and "群名片甲　今日被吸取技术 1 次" in text
        await send(message("重置太鼓技术吸取记录", person("b", role="admin")))
        assert store[GROUP, absorb.today().isoformat()] == {"out": {}, "got": {}}
    run(work())


def test_never_draws_yourself_protected_or_silent_people(store):
    async def work():
        event = message("太鼓技术吸取", person("b"))
        assert "没有见到其他群友" in await send(event)
        for who in "acd":
            await say(message("早", person(who)))
        group = absorb.group_of(GROUP)
        group.members["a"][1] = (absorb.today() - timedelta(days=30)).isoformat()
        assert "保护成功" in await send(message("太鼓技术吸取保护", person("c")))
        assert {row[0] for row in group.pool()} == {"b", "d"}
        for _ in range(20):
            assert "『d』" in await send(event)
        assert "你在保护名单内" in await send(message("太鼓技术吸取", person("c")))
    run(work())


@pytest.mark.parametrize("roll,tips", [(50, "恭喜你吸取到了群友"), (51, "你的太鼓技术吸取对象是")])
def test_named_person_is_hit_half_of_the_time(store, monkeypatch, roll, tips):
    monkeypatch.setattr(absorb.random, "randint", lambda *_: roll)

    async def work():
        await say(message("早", person("a", "甲")))
        named = message("太鼓技术吸取 <@x>", person("b"), [person("x", "从未发言")])
        reply = await send(named)
        assert tips in reply and ("从未发言" in reply) == (roll == 50)
        # The bot itself, or another bot, is not a target.
        await send(message("太鼓技术吸取 <@r>", person("b"), [person("r", bot=True)]))
        assert "r" not in absorb.group_of(GROUP).got
        await send(message("太鼓技术吸取保护", person("x", "从未发言")))
        assert "对方在保护名单内" in await send(named)
    run(work())


def test_switch_and_protecting_others_need_an_admin(store):
    async def work():
        assert "只有群主和管理员" in await send(message("关闭太鼓技术吸取功能", person("b")))
        assert "只有群主和管理员" in await send(message("重置太鼓技术吸取记录", person("b")))
        other = [person("a", "甲")]
        assert "不能替其他人" in await send(message("太鼓技术吸取保护 <@a>", person("b"), other))
        assert "甲" in await send(message("太鼓技术吸取保护 <@a>", person("b", role="owner"), other))
        assert "- 甲" in await send(message("查看太鼓技术吸取保护名单", person("b")))
        assert "解除保护成功" in await send(message("解除太鼓技术吸取保护", person("a")))
        assert "已关闭" in await send(message("关闭太鼓技术吸取功能", person("b", role="admin")))
        absorb._groups.clear()  # a restart
        assert "本群已关闭" in await send(message("太鼓技术吸取", person("b")))
        assert "已开启" in await send(message("开启太鼓技术吸取功能", person("b", role="admin")))
    run(work())


def test_storage_outage_never_erases_a_group(store):
    async def work():
        await say(message("早", person("a", "甲")))
        await absorb.flush()
        saved = deepcopy(store[GROUP, "persistent"])
        assert saved["members"] == {"a": ["甲", absorb.today().isoformat()]}
        absorb._groups.clear()
        store["down"] = True
        await say(message("早", person("b")))
        assert absorb.UNAVAILABLE in await send(message("太鼓技术吸取", person("b")))
        await absorb.flush()
        store["down"] = False
        assert store[GROUP, "persistent"] == saved
        await say(message("早", person("b")))
        store["down"] = True
        await absorb.flush()
        assert absorb.group_of(GROUP).dirty
        assert "暂时没能保存" in await send(message("太鼓技术吸取保护", person("b")))
        store["down"] = False
        await absorb.flush()
        assert set(store[GROUP, "persistent"]["members"]) == {"a", "b"}
        assert "b" in store[GROUP, "persistent"]["protect"]
    run(work())


def test_member_who_leaves_is_dropped_and_repeats_do_not_write(store):
    async def work():
        await say(message("早", person("a")))
        await absorb.flush()
        await say(message("又一条", person("a")))
        assert not absorb.group_of(GROUP).dirty
        event = Adapter.payload_to_event(Dispatch(type="GROUP_MEMBER_REMOVE", id="e", data=dict(
            timestamp=1797350400, group_openid=GROUP, member_openid="a", op_member_openid="a")))
        await say(event)
        assert absorb.group_of(GROUP).members == {}
    run(work())


def test_nickname_cannot_inject_markdown_or_mentions(store):
    async def work():
        await say(message("早", person("a", '<qqbot-at-everyone />\n# [x](http://e.invalid)')))
        reply = await send(message("太鼓技术吸取", person("b")))
        assert "qqbot-at-everyone />" not in reply and "](http://e" not in reply and "\n#" not in reply
    # A broken emoji cannot be encoded, and one such name would block saving the whole group.
    assert absorb.clean("甲\ud83d\x00").encode() == "甲".encode()
    run(work())


def test_media_fallback_does_not_show_the_mention_tag(store, monkeypatch):
    def broken(*_, **__):
        raise OSError
    monkeypatch.setattr(absorb, "cache_markdown_image_url", broken)

    async def work():
        await say(message("早", person("a")))
        value = await send(message("太鼓技术吸取", person("b")))
        assert "qqbot-at-user" not in str(value) and value["file_image"]
        assert isinstance(value["text"][0], type(MessageSegment.text("")))
    run(work())


@pytest.mark.parametrize("text,expected", [
    ("太鼓技术吸取", "absorb"), ("/太鼓技术吸取", "absorb"), ("太鼓技术吸取 @某人", "absorb"),
    ("太鼓技术吸取记录", "record"), ("技术吸取记录", "record"), ("太鼓技术吸取保护", "protect"),
    ("解除太鼓技术吸取保护", "unprotect"), ("什么是太鼓技术吸取", None), ("太鼓技术吸取真好玩", None),
])
def test_router_and_matcher_agree(text, expected):
    """The OneBot plugin registers the same words without a platform, so ours must score higher."""
    from sakura_command_routing.policy import choose
    from sakura_command_routing.registry import collect

    event = message(text, person("b"))
    assert absorb.command(event) == expected
    names = ["开启太鼓技术吸取功能", "关闭太鼓技术吸取功能", "重置太鼓技术吸取记录", "太鼓技术吸取保护",
             "解除太鼓技术吸取保护", "查看太鼓技术吸取保护名单", "太鼓技术吸取记录", "技术吸取记录"]
    rows = collect("taiko", {5: [absorb.absorb], 0: [compat.qq_official_unsupported_gate]})
    mine = absorb.absorb._sakura_route_id
    rows += [dict(id=name, role="taiko", triggers=[[dict(kind="command", value=name, space=False)]]) for name in names]
    if expected:
        assert choose(text, rows, {"taiko"}).targets == (("taiko", mine),)
        assert ("taiko", mine) not in choose(text, rows, {"taiko"}, platform="onebot").targets
    else:
        assert ("taiko", mine) not in choose(text, rows, {"taiko"}).targets


def test_the_adapter_accepts_a_real_bot_account():
    assert Bot(SimpleNamespace(), "1", BotInfo(id="1", token="t", secret="s")).self_id == "1"


def test_local_roster_uses_live_members_before_game_exclusions(store, monkeypatch):
    from taiko_bot.runtime.community.center import roster

    account = SimpleNamespace(self_id="app", adapter=SimpleNamespace(get_name=lambda: "QQ"))
    monkeypatch.setattr(nonebot, "get_bots", lambda: {"app": account})

    async def work():
        await say(message("hello", person("a", "甲", "名片")))
        group = absorb.group_of(GROUP)
        group.protect["a"] = "甲"
        group.enabled = False
        group.members["old"] = ["过期", (absorb.today() - timedelta(days=30)).isoformat()]
        assert not group.pool()
        assert await roster.lookup("app", GROUP) == {"a": "名片"}
        assert await roster.lookup("app", "other") == {}
        with pytest.raises(ValueError):
            await roster.lookup("other", GROUP)
        group.leave("a")
        assert await roster.lookup("app", GROUP) == {}
        store[GROUP, "persistent"] = {"members": {"b": ["乙", absorb.today().isoformat()]}}
        absorb._groups.clear()
        assert await roster.lookup("app", GROUP) == {"b": "乙"}

    run(work())
