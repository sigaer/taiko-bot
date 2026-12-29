"""Message transport configuration and content-free delivery evidence."""
import json
import os
import secrets
from pathlib import Path
from uuid import uuid4


def configure():
    mode = os.getenv("TAIKO_MESSAGE_MODE", "off" if os.getenv("TAIKO_DA2_MODE") == "acceptance" else "live")
    if mode not in {"live", "internal", "off"}:
        raise ValueError("unknown message mode")
    if mode == "off":
        return False, {}
    if mode == "internal":
        if os.environ.get("HOST") != "127.0.0.1" or set(os.listdir("/sys/class/net")) != {"lo"}:
            raise RuntimeError("internal adapters require private networking")
        return True, {"qq_bots": []}
    if os.getenv("TAIKO_DA2_MODE") == "acceptance":
        raise RuntimeError("live transport forbidden in acceptance")
    if "TAIKO_DA2_MODE" not in os.environ:
        return True, {}
    path = Path(os.environ["CREDENTIALS_DIRECTORY"]) / "taiko-qq"
    auth = json.loads(path.read_bytes())
    bots = auth["bots"]
    if len(auth["proxy"]) != 64:
        raise RuntimeError("missing OneBot proxy credential")
    if not bots or not all(b.get("id") and b.get("secret") and b.get("use_websocket") for b in bots):
        raise RuntimeError("missing official QQ WebSocket configuration")
    return True, {"qq_bots": bots, "onebot_v11_access_token": auth["proxy"],
                  "onebot_v11_secret": secrets.token_hex(32)}


def observe(driver):
    from nonebot.adapters import Bot, Event
    from nonebot.matcher import Matcher, current_event, current_matcher
    from nonebot.message import event_preprocessor, run_preprocessor

    seen = set()

    def record(bot, stage, event=None, matcher=None):
        kind = "qq" if bot.adapter.get_name() == "QQ" else "onebot"
        command = "other"
        if event is not None:
            line = event.get_message().extract_plain_text().strip().lower().lstrip("/")
            if line.startswith(("taikoupdate", "更新广场")):
                command = "taikoupdate"
            elif line.split(maxsplit=1)[:1] == ["taiko2026"]:
                command = "taiko2026"
            elif line.startswith(("hirobaupdate", "更新hiroba", "更新ひろば")):
                command = "hiroba_update"
            elif line.startswith("绑定hiroba"):
                command = "hiroba_bind"
            elif line.startswith(("taikob", "b50", "tinfo", "查分", "rating", "推荐", "taiko推荐", "taikorec")):
                command = "query"
            if stage == "incoming" and command == "other":
                if kind in seen:
                    return
                seen.add(kind)
        trace = getattr(event, "_taiko_trace", "-")
        handler = getattr(matcher, "module_name", None) or "-"
        print("transport", kind, stage, command, trace, handler, flush=True)

    @driver.on_bot_connect
    async def connected(bot: Bot):
        record(bot, "connected")

    @driver.on_bot_disconnect
    async def disconnected(bot: Bot):
        record(bot, "disconnected")

    @event_preprocessor
    async def incoming(bot: Bot, event: Event):
        if event.get_type() == "message":
            object.__setattr__(event, "_taiko_trace", uuid4().hex[:12])
            record(bot, "incoming", event)

    @run_preprocessor
    async def matched(bot: Bot, event: Event, matcher: Matcher):
        if event.get_type() == "message":
            record(bot, "matched", event, matcher)

    @Bot.on_called_api
    async def delivered(bot, exception, api, data, result):
        if api not in {"send_msg", "send_group_msg", "send_private_msg", "post_c2c_messages",
                       "post_group_messages", "post_messages", "post_dms_messages"}:
            return
        event = current_event.get(None)
        if event is not None and event.get_type() == "message":
            record(bot, "failed" if exception else "sent", event, current_matcher.get(None))
