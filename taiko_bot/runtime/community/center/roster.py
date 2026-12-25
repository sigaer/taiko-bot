"""Read-only, local access to the official QQ activity pool for Miku."""
import asyncio
import json
import os
from pathlib import Path
import re
import socket
import struct

ADDRESS = Path("/run/taiko-da2-routing/groupmate.sock")


async def lookup(app, group):
    from nonebot import get_bots
    from .absorb import group_of

    # The center's official pool is scoped to its single QQ app.
    accounts = [bot.self_id for bot in get_bots().values() if bot.adapter.get_name() == "QQ"]
    if accounts != [app] or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", group):
        raise ValueError("invalid QQ scope")
    state = await group_of(group).load()
    return {uid: name for uid, name, _ in state.active_members()}


async def handle(reader, writer):
    try:
        peer = writer.get_extra_info("socket").getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
        if struct.unpack("3i", peer)[1] != os.geteuid():
            return
        async with asyncio.timeout(3):
            request = json.loads(await reader.readline())
            members = await lookup(request["app"], request["group"])
            writer.write(json.dumps(members, ensure_ascii=False).encode() + b"\n")
            await writer.drain()
    except Exception as exc:
        from nonebot import logger
        logger.warning("群成员名单读取失败: {}", type(exc).__name__)
    finally:
        writer.close()


def install(driver):
    server = None

    @driver.on_startup
    async def start():
        nonlocal server
        server = await asyncio.start_unix_server(handle, path=ADDRESS, limit=512)
        ADDRESS.chmod(0o600)

    @driver.on_shutdown
    async def stop():
        if server is not None:
            server.close()
            await server.wait_closed()
            ADDRESS.unlink(missing_ok=True)
