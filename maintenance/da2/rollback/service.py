"""0.51.1 rollback. Keep acknowledged recommendation receipts for the restored writer."""
import asyncio
from time import time

from .qq import ROUTE
from .request_identity import refuse

NOTICE = '真希奈正在维护，兑换与结算暂时关闭。更新后的成绩会在恢复后核对。'


async def handle_text(actor, text, reader, engine, send, *, clock=time, diagnose=None, send_rendered=None,
                      request_key=''):
    if not ROUTE.fullmatch(text.strip()):
        return False
    if request_key and not await asyncio.to_thread(refuse, engine.ledger, request_key):
        return True
    if send is not None:
        await send(NOTICE, None)
    else:
        from .presentation.models import RenderedReply
        await send_rendered(RenderedReply(NOTICE, ()), None)
    return True


def sync_sheet_delivery(reader, actor, player, engine, now):
    # BatchStore.deliver has already persisted the authorized receipt.
    # Advancing the old sync cursor would hide it from the restored code.
    return False


def settle_for_sheet(reader, actor, player, engine, now):
    return frozenset()
