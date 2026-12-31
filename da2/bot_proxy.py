"""Private Viewer channel. The caller cannot select a database, role or Python command."""
import asyncio
import json
import os
from pathlib import Path
import pwd
import socket
import struct

from .ops.production import settings, internal_writer

ADDRESS = Path('/run/taiko-bot-proxy/viewer.sock')


class Denied(Exception):
    def __init__(self, status=403, message='没有访问该账号的权限。'):
        self.status, self.message = status, message


def authorize(cur, actor, scope, principal=None, source=None, provider=None, expected=None):
    cur.execute('SELECT identity.bot_proxy_authorize(%s::jsonb,%s,%s,%s,%s)',
                (json.dumps(actor), scope, principal, source, provider))
    grant = cur.fetchone()[0]
    if not grant or expected and expected != grant:
        raise Denied()
    return grant


def dispatch(request):
    from . import proxy_bindings, proxy_scores
    from taiko_bot.runtime.player.center.bot_qq_migration import QqMigrationDenied
    from taiko_bot.runtime.player.center.bot_binding_mutation import BotBindingMutationRejected
    from taiko_bot.runtime.player.center.bot_binding_authority import BotBindingDenied

    service, run, _, pin = settings()
    if service != 'bot' or not pin or not internal_writer() or request['run'] != run or request['pin'] != pin:
        raise Denied()
    op, actor, body = request['operation'], request['actor'], request['payload']
    try:
        if op in ('rows', 'binding'):
            return proxy_bindings.binding(actor, body, op == 'rows')
        if op == 'token':
            return proxy_bindings.token(actor, body)
        if op == 'qq':
            return proxy_bindings.qq(actor, body)
        if op == "viewer_hiroba_verification":
            from .hiroba_verification import verify
            return verify(actor, body)
        if op == 'hiroba_status':
            return proxy_scores.status(actor, body['target'])
        if op == 'hiroba_bind':
            return proxy_scores.bind(actor, body)
        if op in ('account_hiroba', 'account_hiroba_receipt'):
            return proxy_scores.account_sync(actor, body, replay=op == 'account_hiroba_receipt')
        if op == 'update':
            return proxy_scores.update(actor, body)
        raise Denied()
    except QqMigrationDenied as e:
        raise Denied(e.status, str(e)) from None
    except BotBindingMutationRejected as e:
        raise Denied(409, str(e) or '当前绑定不可用。') from None
    except BotBindingDenied:
        raise Denied() from None


async def handle(reader, writer):
    try:
        peer = writer.get_extra_info('socket').getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
        if struct.unpack('3i', peer)[1] != pwd.getpwnam('taiko-viewer').pw_uid:
            raise Denied()
        request = json.loads(await asyncio.wait_for(reader.readline(), 10))
        result = await asyncio.to_thread(dispatch, request)
        message = dict(ok=True, value=result)
    except Denied as e:
        message = dict(ok=False, status=e.status, message=e.message)
    except Exception as e:
        from nonebot import logger
        logger.warning('Bot proxy request failed ({})', type(e).__name__)
        message = dict(ok=False, status=503, message='账号服务暂时不可用，请稍后重试。')
    try:
        writer.write((json.dumps(message, ensure_ascii=False, allow_nan=False)+'\n').encode())
        await writer.drain()
    finally:
        writer.close()


def install(driver):
    server = None

    @driver.on_startup
    async def open_proxy():
        nonlocal server
        if settings()[0] != 'bot' or not internal_writer():
            raise RuntimeError('Invalid Bot proxy service')
        server = await asyncio.start_unix_server(handle, path=ADDRESS, limit=32768)
        ADDRESS.chmod(0o660)

    @driver.on_shutdown
    async def close_proxy():
        if server is not None:
            server.close()
            await server.wait_closed()
