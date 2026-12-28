"""One QQ request owns one native grant, transaction and delivery receipt."""
import asyncio
from contextlib import AsyncExitStack, ExitStack
from contextvars import copy_context
from dataclasses import dataclass, replace
import logging
from time import monotonic, perf_counter_ns, time
from uuid import uuid4
from weakref import WeakValueDictionary

from taiko_bot.runtime.request_timing import phase, record_queue

from .qq import Command, PAGE_SIZE, parse
from .button_metrics import invocation, mark
from .diagnostics import command_diagnostics
from .presentation import copy, render
from .display_projection import player_name, project
from .presentation.models import RenderedReply
from .presentation.render import help_reply
from . import button_scope, sharing, visits
from .native import NativeReadError
from .growth_sync import StaleEvaluation
from .request_slots import admission
from .request_identity import refuse
from .delivery_retry import transient as _transient


_ACTOR_LOCKS = WeakValueDictionary()
_PLAYER_LOCKS = WeakValueDictionary()
# Last resort during a complete outage, when even the short durable
# receipt retry queue is unreachable. No local copy of a PG ledger.
_UNSAVED = {}
_UNSAVED_PLAYERS, _UNSAVED_REPLIES = 256, 8
_LOG = logging.getLogger(__name__)


class AlreadyRefused(NativeReadError):
    """The grant failed, but a prior delivery owns the rejection notice."""


@dataclass(frozen=True)
class PreparedReply:
    reply: RenderedReply
    diagnostics: dict
    receipt: visits.Receipt
    preview: str = ''
    basis: dict | None = None


async def _worker(function, *args):
    # Always wait for the real worker before closing its grant or returning
    # its connection, even if the handler is cancelled more than once.
    queued = perf_counter_ns()
    def run():
        record_queue('makina.worker_queue', queued)
        return function(*args)
    work = asyncio.get_running_loop().run_in_executor(None, copy_context().run, run)
    cancelled = None
    while not work.done():
        try:
            await asyncio.shield(work)
        except asyncio.CancelledError as error:
            cancelled = error
    result = work.result()
    if cancelled is not None:
        raise cancelled
    return result


def _prepare(engine, grant, command: Command, now, request_key=None):
    state = engine.execute(grant, command.verb, command.number, now=now,
                           validate=grant.verify, preference=command.preference, page=command.page, page_size=PAGE_SIZE,
                           page_name=command.page_name, request_key=request_key, command=command)
    if state is None:
        return None
    with phase('makina.screen_dto'):
        screen = project(command, state, grant.display_charts)
        # Several players share one chat; the picture says whose it is. The name
        # is cosmetic, so a grant without scores simply draws none.
        anonymous = command.verb in ('r2.share', 'r2.confirm', 'r2.cancel')
        name = '' if anonymous else player_name(getattr(grant, 'current', None))
        reply = replace(render(screen), player=name)
    receipt = visits.prepare(command, state, screen, now=now)
    if request_key and (command.conversation or visits.changes_state(command.verb)):
        receipt = replace(receipt, reserved=True)
    return PreparedReply(reply, command_diagnostics(state), receipt,
                         getattr(state.get('collection_outcome'), 'preview', ''), state.get('edition'))


def sync_sheet_delivery(reader, actor, player, engine, now):
    with reader.grant(actor) as grant:
        if grant.player_id == str(player):
            engine.sync_sheet_delivery(grant, now=now)


def settle_for_sheet(reader, actor, player, engine, now):
    """Settle existing practices and recover durable acknowledged recommendation sheets.

    Returns the charts rewarded at this score version. A sheet for any account
    other than the actor's own selected one changes nothing.
    """
    with reader.grant(actor) as grant:
        if grant.player_id != str(player):
            return frozenset()
        result = engine.execute(grant, now=now, validate=grant.verify, page_name='换批结算')
    return frozenset(result['settled_charts'])


async def handle_text(actor, text, reader, engine, send, *, clock=time, diagnose=None, send_rendered=None,
                      request_key=None, conversation='', open_runtime=None, qq_buttons=False, bot_id='', rotate=None, reference=None,
                      sync=None, celebrate=None):
    """Use a prebuilt (reader, engine) or open both on admission via open_runtime.

    send(text, verify) returns only on confirmed delivery, raises on failed/unknown delivery.
    """
    command = parse(text)
    if command is None:
        return False
    if qq_buttons:
        from .card_choices import incoming
        command = incoming(text, command, reference)
    invocation(command)
    from .interaction import direct
    # A type-2 press is indistinguishable from typed text. If this exact
    # navigation would need to settle, require a separate explicit instruction.
    browse = qq_buttons and command.verb != 'settle' and direct(command) and (command.page_name != '主页' or text.strip() == 'makina 主页')
    command = replace(command, conversation=conversation, attempt=uuid4().hex, browse=browse,
                      bot=str(bot_id) if qq_buttons and request_key and conversation and bot_id else '')
    if command.verb == 'sync_settle':
        from .sync_settle import run
        return await run(actor, command, reader, engine, send, clock, send_rendered, request_key,
                         open_runtime, sync, celebrate)
    if command.page_name in ('用法', '帮助'):
        if command.verb == 'unknown' and ('~' in text or ' #' in text):
            reply = (RenderedReply('旧按钮已失效，请重新选择。', (('返回主页', 'makina 主页'), ('查看帮助', 'makina 帮助')))
                     if command.bot else RenderedReply(copy.STALE_BUTTON, (('查看帮助', 'makina 帮助'),)))
        else:
            reply = help_reply()
        if send_rendered:
            if command.bot:
                from .quick_actions import with_keyboard
                reply = with_keyboard(reply, reply.controls)
            await send_rendered(reply, None)
        else:
            await send(reply.text, None, controls=reply.controls)
        return True
    # Queue bursts from a single QQ account before opening a score lease.
    # A second platform identity can select the same game account, hence
    # the separate, verified player lock around choosing a line and ACK.
    lock = _ACTOR_LOCKS.setdefault(actor, asyncio.Lock())
    async with admission(lock, wait=visits.LEASE / 2, request_key=request_key) as accepted, AsyncExitStack() as held:
        if not accepted:
            return True
        # Reading the current rules can wait on a database connection. Do
        # it inside the request budget and before taking any score lease.
        if open_runtime is not None:
            if reader is not None or engine is not None:
                raise ValueError('supply a runtime or its factory, never both')
            with phase('makina.open_runtime'):
                reader, engine = await _worker(open_runtime)
        # Preserve the actual exception on exit. A successful grant performs
        # one final fence, but a broken session must not retry it on close.
        stack = ExitStack()
        held.push_async_exit(lambda *exc: _worker(stack.__exit__, *exc))
        return await _authorized_text(actor, command, reader, engine, send, clock, diagnose, send_rendered,
                                      request_key, stack, rotate if reference != '' else None)


def _remember(key, item):
    waiting = _UNSAVED.pop(key, ())
    while len(_UNSAVED) >= _UNSAVED_PLAYERS:
        _UNSAVED.pop(next(iter(_UNSAVED)))
    _UNSAVED[key] = (*waiting, item)[-_UNSAVED_REPLIES:]


def _record(ledger, grant, receipt, request, now, attempt):
    key, score = (str(ledger.path), grant.player_id), visits.score_key(grant, now)
    for retry in (False, True):
        try:
            saved = visits.acknowledge(ledger, grant, receipt, request, now, attempt=attempt, score=score, defer=retry)
            mark(ack=int(bool(saved)))
            return
        except Exception as error:
            if not _transient(error):
                _release(ledger, grant.player_id, attempt)
                raise
            if retry:
                _remember(key, (grant.binding_observation, receipt, request, now, attempt, score))
                raise


def _recover(ledger, grant):
    """Save this account's confirmed replies first, so none of their events is told twice."""
    key = str(ledger.path), grant.player_id
    waiting = _UNSAVED.pop(key, ())
    for index, item in enumerate(waiting):
        binding, receipt, request, now, attempt, score = item
        if binding != grant.binding_observation:
            # Another binding of the same game account can neither save nor discard it.
            _remember(key, item)
            continue
        try:
            visits.acknowledge(ledger, grant, receipt, request, now, attempt=attempt, score=score)
        except Exception as error:
            if _transient(error):
                for later in waiting[index:]:
                    _remember(key, later)
                _LOG.warning('Makina confirmed receipt still waiting: %s', type(error).__name__)
                return
            _release(ledger, grant.player_id, attempt)
            _LOG.warning('Makina confirmed receipt rejected: %s', type(error).__name__)


def _release(ledger, player, attempt, sent=None):
    # Best effort: an intent that cannot be updated expires by itself.
    try:
        visits.release(ledger, player, attempt, sent=sent)
    except Exception as error:
        _LOG.warning('Makina send intent left to expire: %s', type(error).__name__)


async def _reserve(engine, grant, command, prepared, clock, request_key, attempt):
    """Hold the events of this reply against other processes. No write transaction spans the send."""
    # Actions already claimed their request inside the write transaction.
    # A competing ACK for a hint (e.g. the nickname offer) must never
    # re-run the action or discard its result. ACK still records the hint.
    if visits.changes_state(command.verb):
        return prepared, None
    known, busy, deadline = frozenset(), None, 0
    request = request_key if command.conversation else None
    while prepared and (request or visits.celebrations(prepared.receipt)):
        events = visits.celebrations(prepared.receipt)
        expired = busy if monotonic() >= deadline else None
        claim = await _worker(
            lambda: visits.claim(engine.ledger, grant.player_id, events, attempt, clock, known=known,
                                 expired_by=expired, request=request, recheck=grant.verify))
        if claim.status == 'duplicate':
            return None, None
        if claim.status == 'claimed':
            return prepared, claim
        if claim.status == 'busy':
            if busy is None or expired is not None:
                busy, deadline = claim.at, monotonic() + visits.LEASE
            await asyncio.sleep(.25)
            continue
        prepared = await _worker(_prepare, engine, grant, command, int(clock()), request_key)
        if prepared and visits.celebrations(prepared.receipt) == events:
            known = frozenset(events)
    return prepared, None


def _preflight(verify, prepared, grant, command, request_key):
    """Only before the first transport attempt may we substitute a status for a stale card."""
    try:
        verify()
    except sharing.PreviewChanged as changed:
        from .presentation.keepsakes import share_notice

        grant.verify()
        reply = share_notice(changed.outcome, prepared.reply.screen.feature.back)
        receipt = visits.Receipt(command.page_name, bond_level=prepared.receipt.bond_level,
                                 reserved=prepared.receipt.reserved)
        return PreparedReply(reply, prepared.diagnostics, receipt)
    return prepared


def _signed_receipt(receipt, result, started, now):
    from .editions import signed
    if not receipt.edition:
        return receipt
    timely = 0 <= now - started[0] < visits.LEASE and monotonic() - started[1] < visits.LEASE
    reference = getattr(result, 'reference', '') if timely else ''
    mark(contextual=1, late=int(not timely))
    return replace(receipt, edition=signed(receipt.edition, reference, now))


async def _authorized_text(actor, command, reader, engine, send, clock, diagnose, send_rendered, request_key, stack, rotate):
    reserved = False
    try:
        with phase('makina.native_grant'):
            grant = await _worker(stack.enter_context, reader.grant(actor, delivery=True))
        # 0.52.0 tags bind a product number, not the revision of a quote.
        # A later quote for the same bundle could otherwise authorize a different price.
        if not button_scope.matches(grant, command) or (command.button_ref and command.verb == 'purchase'):
            raise button_scope.StaleButton()
        # The event loop serializes one player's celebration selection through
        # ACK. Other processes are held off by the persisted intent. No
        # database write lease spans a network send.
        lock = _PLAYER_LOCKS.setdefault(grant.player_id, asyncio.Lock())
        async with lock:
            if (str(engine.ledger.path), grant.player_id) in _UNSAVED:
                await _worker(_recover, engine.ledger, grant)
                pending = _UNSAVED.get((str(engine.ledger.path), grant.player_id), ())
                if request_key and any(item[2] == request_key for item in pending):
                    # This process already observed the successful transport.
                    # A retry of its receipt must not repeat the send.
                    return True
            if command.verb == 'select' and not command.edition:
                raise button_scope.StaleButton()
            if command.edition:
                from .editions import resolve
                command = await _worker(resolve, engine.ledger, grant, command, clock, request_key)
                mark(matched=1)
            if command.verb == 'rotate':
                from functools import partial
                from .editions import claim_rotation
                if rotate is None:
                    raise button_scope.StaleButton()
                await rotate(grant, partial(claim_rotation, engine.ledger, grant, command, request_key, clock))
                return True
            attempt = command.attempt
            prepared = await _worker(_prepare, engine, grant, command, int(clock()), request_key)
            if prepared and command.edition and visits.changes_state(command.verb):
                mark(committed=1)
            prepared, claim = await _reserve(engine, grant, command, prepared, clock, request_key, attempt)
            if prepared is None:
                return True
            if diagnose:
                diagnose(prepared.diagnostics)
            reserved = prepared.receipt.reserved or bool(visits.celebrations(prepared.receipt))
            request = request_key if command.conversation else None

            def verify():
                nonlocal claim
                # Include the time spent rendering and preparing media.
                # Ordinary sends keep their original single reservation.
                if claim and claim.keys and int(clock()) - claim.at >= visits.LEASE / 2:
                    claim = visits.renew_read(engine.ledger, grant.player_id, attempt, request, clock, claim)
                grant.verify()
                if command.verb in ('r2.share', 'r2.confirm') and prepared.reply.card:
                    preview = command.attempt if command.verb == 'r2.share' else prepared.preview
                    sharing.verify_share(engine.ledger, grant, command, preview, prepared.reply.screen.feature.card,
                                         int(clock()))

            try:
                prepared = await _worker(_preflight, verify, prepared, grant, command, request_key)
                if command.bot and prepared.basis:
                    from .quick_actions import bind
                    prepared = await _worker(bind, engine.ledger, grant, command, prepared)
                reply = prepared.reply
                started = int(clock()), monotonic()
                if send_rendered:
                    result = await send_rendered(reply, verify)
                else:
                    result = await send(reply.text, verify, controls=reply.keyboard or reply.controls)
            except BaseException:
                if reserved:
                    await _worker(_release, engine.ledger, grant.player_id, attempt)
                raise
            if result is not False:
                with phase('makina.acknowledge'):
                    now = int(clock())
                    receipt = _signed_receipt(prepared.receipt, result, started, now)
                    await _worker(_record, engine.ledger, grant, receipt, request_key, now, attempt)
            elif reserved:
                await _worker(_release, engine.ledger, grant.player_id, attempt, False)
        return True
    except visits.Superseded:
        return True
    except (button_scope.StaleButton, button_scope.NeedsSync, StaleEvaluation) as error:
        mark(reject=('sync' if isinstance(error, button_scope.NeedsSync) else
                     'missing' if command.verb == 'select' and not command.edition else
                     'unmatched' if command.verb == 'select' else 'stale'))
        if await _worker(refuse, engine.ledger, request_key):
            notice = copy.STALE_EVALUATION if isinstance(error, StaleEvaluation) else copy.STALE_BUTTON
            if command.button_ref and command.verb == 'purchase':
                notice = '旧兑换按钮已失效，请发「makina 商店」重新选择并核对价格。'
            if isinstance(error, button_scope.NeedsSync):
                notice = '当前账号的练习进度待更新。请先发送「makina」核对并更新，再打开这一页。'
            reply = RenderedReply(notice, (('查看帮助', 'makina 帮助'),))
            offer = ''
            if command.bot:
                from .editions import MissingReceipt, rotation_offer
                from .quick_actions import recovery
                # Never reuse this failed request. Only a second, independently
                # acknowledged QQ message may authorize the new choice.
                if (rotate and command.selection == '换一批' and
                        (not command.edition or isinstance(error, MissingReceipt))):
                    offer = await _worker(rotation_offer, engine.ledger, grant, command, int(clock()))
                reply = recovery(command, error, confirm_rotation=bool(offer))
            started = int(clock()), monotonic()
            if send_rendered:
                result = await send_rendered(reply, grant.verify)
            else:
                result = await send(reply.text, grant.verify, controls=reply.keyboard or reply.controls)
            if offer and result is not False:
                now = int(clock())
                receipt = _signed_receipt(visits.Receipt('换批确认', edition=offer), result, started, now)
                await _worker(_record, engine.ledger, grant, receipt, request_key, now, command.attempt)
        return True
    except NativeReadError as error:
        # Before a player has claimed this id, even a read could replay
        # against an entirely different account. After a claim, the existing
        # intent allows only the original player to retry an unknown send.
        if request_key and not reserved and not await _worker(refuse, engine.ledger, request_key):
            raise AlreadyRefused(error.code) from error
        raise
