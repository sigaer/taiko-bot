"""0.51.1 rollback. Keep acknowledged recommendation receipts for the restored writer."""
import asyncio
from hashlib import sha256
from time import time

from .qq import ROUTE
from .request_identity import refuse

NOTICE = '真希奈正在维护，兑换与结算暂时关闭。更新后的成绩会在恢复后核对。'


def _first_notice(ledger, request):
    # Seal the inbound message before any further lookup or network call.
    # An old successful send or a still-reserved R2 action is not a new
    # maintenance request, even after a rebind. Read only the existence of
    # run-scoped keys, never player data. A deferred ACK keeps its own key.
    if not refuse(ledger, request):
        return False
    digest = sha256(request.encode()).hexdigest()
    with ledger.snapshot() as conn:
        return conn is not None and conn.execute(
            'SELECT 1 FROM makina_visit WHERE request_key=? UNION ALL '
            'SELECT 1 FROM makina_send_intent WHERE event_key IN (?,?,?) LIMIT 1',
            (request, 'action/' + digest, 'request/' + digest, 'receipt/' + digest)).fetchone() is None


async def handle_text(actor, text, reader, engine, send, *, clock=time, diagnose=None, send_rendered=None,
                      request_key=''):
    if not ROUTE.fullmatch(text.strip()):
        return False
    if request_key and not await asyncio.to_thread(_first_notice, engine.ledger, request_key):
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
