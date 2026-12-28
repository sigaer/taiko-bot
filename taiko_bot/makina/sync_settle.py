"""Release the metadata request before a long update, then open a fresh, fenced settlement."""
import asyncio
from contextlib import AsyncExitStack, ExitStack
from dataclasses import replace
from time import monotonic

from taiko_bot.portfolio.acceptance import digest
from . import delivery_retry, visits
from .button_metrics import mark
from .native import NativeReadError
from .presentation.update import failed, settled
from .request_identity import refuse, update_claim
from .request_slots import admission
from .sync_result import Update, dismiss, pending, read_result, remember_failed


async def run(actor, command, reader, engine, send, clock, send_rendered, request, open_runtime, sync, celebrate):
    from .service import _ACTOR_LOCKS, _worker, _record, _release, _recover

    qq = bool(command.bot)

    async def post(reply, verify=None):
        if send_rendered:
            return await send_rendered(reply, verify)
        return await send(reply.text, verify, controls=reply.keyboard or reply.controls)

    inbound = request

    async def failure(reason, source=''):
        if await _worker(refuse, engine.ledger, inbound):
            await post(failed(reason, qq, source))

    if not sync or not request or command.button_ref:
        await post(failed('busy', qq))
        return True
    # Use the existing cross-run inbox, separate from the settlement request.
    # A crash after the upstream accepted a request can never trigger a second pull.
    if open_runtime:
        reader, engine = await _worker(open_runtime)
    first = await _worker(update_claim, engine.ledger, request, int(clock()))
    try:
        owner = await _worker(reader.provider.native_binding, actor)
    except NativeReadError as error:
        if first:
            mark(sync='denied')
            await failure(error.code)
        return True
    if owner.source not in ('wahlap', 'hiroba') or not owner.current:
        if first:
            mark(sync='unsupported')
            await failure('manual' if owner.source == 'manual' else 'unavailable')
        return True
    mark(source=owner.source)
    summary = Update(owner, command)
    if first:
        failed_request = await _worker(pending, engine.ledger, owner, command, int(clock()))
        if failed_request:
            request, first = failed_request, False
    if first:
        started = monotonic()
        try:
            result = await sync(summary)
        except NativeReadError:
            result = dict(ok=False, reason='changed')
        except Exception:
            result = dict(ok=False, reason='upstream')
        finally:
            mark(sync_ms=int(1000 * (monotonic() - started)))
        if not result.get('ok') or not summary.publication:
            reason = result.get('reason', 'upstream')
            mark(sync=reason)
            await failure(reason, owner.source)
            return True
        summary.promotion = result.get('danPromotion')
        mark(sync='ok')
    else:
        # Do not take a score lease for another worker's in-flight update.
        facts, reason = await _worker(read_result, engine.ledger, owner, command, request, int(clock()))
        if not facts:
            if reason:
                await failure(reason)
            mark(sync=reason or 'duplicate')
            return True
        mark(sync='recovered')

    attempted = False
    try:
        if first:
            await _worker(lambda: update_claim(engine.ledger, request, int(clock()), committed=True))
        lock = _ACTOR_LOCKS.setdefault(actor, asyncio.Lock())
        async with admission(lock, wait=visits.LEASE / 2, request_key=request) as accepted, AsyncExitStack() as held:
            if not accepted:
                if first:
                    await failure('settle')
                return True
            if open_runtime:
                reader, engine = await _worker(open_runtime)
            stack = ExitStack()
            held.push_async_exit(lambda *exc: _worker(stack.__exit__, *exc))
            grant = await _worker(stack.enter_context, reader.grant(actor, delivery=True))
            if not first:
                summary.publication = dict(commitId=grant.publication_id, sequence=grant.sequence)
                if digest(summary.publication) != facts['publication']:
                    await _worker(dismiss, engine.ledger, owner, command, request)
                    await failure('expired')
                    return True
            await _worker(summary.verify, grant)
            if first:
                started = monotonic()
                settle = replace(command, page_name='结算', verb='settle', browse=False)
                try:
                    facts = await _worker(lambda: engine.execute(
                        grant, 'settle', now=int(clock()), validate=grant.verify, page_name='结算',
                        command=settle, request_key=request, sync_result=summary))
                finally:
                    mark(settle_ms=int(1000 * (monotonic() - started)))
                if not facts:
                    return True
                mark(settle='ok', committed=1)
            else:
                await _worker(_recover, engine.ledger, grant)
                with_defer = await _worker(_queued, engine.ledger, grant, request)
                if with_defer:
                    return True
            claim = await _worker(lambda: visits.claim(engine.ledger, owner.player_id, (), command.attempt, clock,
                                                      request=request, recheck=grant.verify))
            if claim.status != 'claimed':
                return True
            try:
                if first and celebrate and summary.promotion:
                    await celebrate(grant, result)
                reply = settled(facts, qq, recovered=not first)
                attempted = True
                sent = await post(reply, grant.verify)
            except BaseException:
                await _worker(_release, engine.ledger, owner.player_id, command.attempt)
                if attempted:
                    await _worker(remember_failed, engine.ledger, owner, command, request, int(clock()))
                raise
            if sent is False:
                await _worker(_release, engine.ledger, owner.player_id, command.attempt, False)
                await _worker(remember_failed, engine.ledger, owner, command, request, int(clock()))
            else:
                receipt = visits.Receipt(command.page_name, reserved=True)
                await _worker(_record, engine.ledger, grant, receipt, request, int(clock()), command.attempt)
                if not first:
                    await _worker(dismiss, engine.ledger, owner, command, request)
                    if request != inbound:
                        await _worker(refuse, engine.ledger, inbound)
    except Exception as error:
        if attempted:
            raise
        changed = isinstance(error, NativeReadError) and error.code in ('changed', 'merged', 'unbound')
        mark(settle='changed' if changed else 'failed', error_type=type(error).__name__)
        await failure('changed' if changed else 'settle')
    return True


def _queued(ledger, grant, request):
    with ledger.snapshot() as conn:
        waiting, delivered = delivery_retry.status(conn, grant, request)
        return delivered or waiting and any(item['request'] == request for item in delivery_retry._waiting(conn, grant))
