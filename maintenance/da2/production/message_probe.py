"""Exercise the installed adapters only inside the isolated Bot runtime."""
import asyncio
from contextlib import AsyncExitStack
import json
import os
from pathlib import Path
import secrets
import time

assert os.environ.get("TAIKO_MESSAGE_MODE") == "internal"
assert os.environ.get("HOST") == "127.0.0.1" and os.listdir("/sys/class/net") == ["lo"]
assert not (Path(os.environ["CREDENTIALS_DIRECTORY"]) / "taiko-qq").exists()
Path("/tmp/da2").mkdir(exist_ok=True)
os.chdir("/tmp/da2")
import sys
sys.path[:0] = ["/opt/taiko-da2/final-1214/" + part for part in ("bot", "lib", "ops")]
import nonebot
from taiko_bot.bootstrap import create_app
from nonebot.adapters.qq import Bot
from nonebot.adapters.qq.config import BotInfo
from nonebot.adapters.qq.models.payload import Dispatch
from websockets.asyncio.client import connect
import uvicorn

app = create_app()


async def probe():
    adapter = nonebot.get_adapter("QQ")
    bot = Bot(adapter, "9999988", BotInfo(id="9999988", secret="unused"))
    replies = asyncio.Queue()

    async def sink(bot, api, **data):
        await replies.put((api, data))
        return {"id": "local"}

    adapter._call_api = sink
    adapter.bot_connect(bot)
    async with AsyncExitStack() as group:
        for index in range(21):
            self_id = 9999900 + index
            ws = await group.enter_async_context(connect(
                "ws://127.0.0.1:37564/onebot/v11/ws", proxy=None,
                additional_headers={"X-Self-ID": str(self_id), "X-Client-Role": "Universal"}))
        await asyncio.sleep(.2)
        from da2.control_switch import active
        from da2.control_routing import hashed
        with active(readonly=True) as cur:
            cur.execute("SELECT count(*) FROM control.route_member WHERE scope_hash=ANY(%s)",
                        ([hashed("OneBot V11:" + str(9999900+i)) for i in range(21)],))
            assert cur.fetchone() == (21,)
            print("PG routes 21/21")
        for text in (("查定数 9.5",) if os.getenv("IMAGE_PROBE") else
                     ("taikoupdate", "查分", "taikob20", "taikorec", "taiko2025")):
            mid = secrets.randbelow(2**30)
            event = dict(post_type="message", message_type="private", sub_type="friend",
                         self_id=self_id, user_id=9999998, time=int(time.time()), message_id=mid,
                         message=text, raw_message=text, font=0, sender={"user_id": 9999998})
            await ws.send(json.dumps(event))
            response = json.loads(await asyncio.wait_for(ws.recv(), 20))
            print("onebot reply", response["action"], str(response["params"]["message"])[:160])
            await ws.send(json.dumps(dict(status="ok", retcode=0, data={"message_id": mid+1}, echo=response["echo"])))
            assert response["action"] in {"send_msg", "send_private_msg"}
            if text == "taikoupdate":
                assert "Wahlap" in str(response)
            if text == "taiko2025":
                assert "下线" in str(response)
            if text == "查定数 9.5":
                assert any(seg["type"] == "image" for seg in response["params"]["message"])
            elif text != "taikoupdate":
                continue
            sender = "A" * 32
            adapter.dispatch_event(bot, Dispatch(type="C2C_MESSAGE_CREATE", data={
                "id": secrets.token_hex(10), "content": text, "timestamp": "2026-12-14T12:00:00+08:00",
                "author": {"id": sender, "user_openid": sender}}))
            api, data = await asyncio.wait_for(replies.get(), 15)
            print("qq reply", api, str(data.get("content"))[:150])
            assert api == "post_c2c_messages"
            if text == "taikoupdate":
                assert "Wahlap" in str(data)
            else:
                assert "https://viewer.sakura-bot.cn/qqbot-cache/taiko/" in str(data)
                assert any(Path("/tmp/markdown").iterdir())
                print("QQ image URL and file verified")
    adapter.bot_disconnect(bot)
    await asyncio.sleep(.4)


async def main():
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=37564, log_level="warning"))
    task = asyncio.create_task(server.serve())
    while not server.started:
        if task.done():
            raise RuntimeError("startup failed")
        await asyncio.sleep(.1)
    try:
        await probe()
    finally:
        server.should_exit = True
        await task
    print("INTERNAL PASS")


asyncio.run(main())
