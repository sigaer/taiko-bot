"""One QQ request owns one native grant, transaction and delivery receipt."""
import asyncio
from contextlib import ExitStack
from dataclasses import dataclass, replace
from time import perf_counter_ns, time

from taiko_bot.runtime.request_timing import phase, record_queue

from .qq import Command, PAGE_SIZE, parse
from .diagnostics import command_diagnostics
from .presentation import render
from .display_projection import player_name, project
from .display_catalog import load_catalog
from .presentation.models import RenderedReply
from .presentation.render import help_reply


@dataclass(frozen=True)
class PreparedReply:
    reply: RenderedReply
    diagnostics: dict


async def _worker(function, *args):
    # A cancelled handler must not release its shared lease while its SQLite
    # transaction or read is still running in an executor thread.
    queued = perf_counter_ns()
    def run():
        record_queue('makina.worker_queue', queued)
        return function(*args)
    work = asyncio.create_task(asyncio.to_thread(run))
    try:
        return await asyncio.shield(work)
    except asyncio.CancelledError:
        await work
        raise


def _prepare(engine, grant, command: Command, now):
    state = engine.execute(grant, command.verb, command.number, now=now,
                           validate=grant.verify, preference=command.preference, page=command.page, page_size=PAGE_SIZE,
                           page_name=command.page_name)
    with phase('makina.screen_dto'):
        screen = project(command, state, load_catalog(grant._songs))
        # Several players share one chat; the picture says whose it is. The name
        # is cosmetic, so a grant without scores simply draws none.
        reply = replace(render(screen), player=player_name(getattr(grant, 'current', None)))
    return PreparedReply(reply, command_diagnostics(state))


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
        result = engine.execute(grant, now=now, validate=grant.verify, page_name='结算')
    return frozenset(result['settled_charts'])


async def handle_text(actor, text, reader, engine, send, *, clock=time, diagnose=None, send_rendered=None):
    """send(text, verify) returns only on confirmed delivery, raises on failed/unknown delivery."""
    command = parse(text)
    if command is None:
        return False
    if command.page_name in ('用法', '帮助'):
        reply = help_reply()
        await send(reply.text, None, controls=reply.controls)
        return True
    stack = ExitStack()
    try:
        with phase('makina.native_grant'):
            grant = await _worker(stack.enter_context, reader.grant(actor))
        prepared = await _worker(_prepare, engine, grant, command, int(clock()))
        if diagnose:
            diagnose(prepared.diagnostics)
        await _worker(grant.verify)
        reply = prepared.reply
        if send_rendered:
            await send_rendered(reply, grant.verify)
        else:
            await send(reply.text, grant.verify, controls=reply.controls)
        return True
    finally:
        await _worker(stack.close)
