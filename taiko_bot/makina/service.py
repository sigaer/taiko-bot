"""One QQ request owns one native grant, transaction and delivery receipt."""
import asyncio
from collections import defaultdict
from contextlib import ExitStack
from dataclasses import dataclass
from time import time

from .qq import Command, PAGE_SIZE, parse
from .diagnostics import command_diagnostics
from .presentation import render
from .display_projection import project
from .display_catalog import load_catalog
from .presentation.controls import practice_page
from .presentation.models import RenderedReply
from .presentation.render import help_reply


@dataclass(frozen=True)
class PreparedReply:
    reply: RenderedReply
    shown: tuple
    diagnostics: dict


async def _worker(function, *args):
    # A cancelled handler must not release its shared lease while its SQLite
    # transaction or read is still running in an executor thread.
    work = asyncio.create_task(asyncio.to_thread(function, *args))
    try:
        return await asyncio.shield(work)
    except asyncio.CancelledError:
        await work
        raise


def _prepare(engine, grant, command: Command, now):
    state = engine.execute(grant, command.verb, command.number, now=now,
                           validate=grant.verify, preference=command.preference, page=command.page, page_size=PAGE_SIZE)
    visible = set()
    if command.page_name in ('任务', '委托', '详情'):
        visible = {(action['batchId'], action['actionId']) for action in grant.actions()}
    screen = project(command, state, load_catalog(grant._songs))
    reply = render(screen)
    shown = []
    if screen.page in ('practices', 'commissions'):
        rows = practice_page(screen)
    elif screen.page == 'detail':
        rows = [row for row in screen.practices if row.number == screen.selected_practice]
    else:
        rows = ()
    sources = {row['id']: row['spec'] for row in state['missions']}
    for row in rows:
        spec = sources[row.number]
        action = spec.get('action') or {}
        reference = (action.get('batchId'), action.get('actionId'))
        if row.exposure_eligible and reference in visible and spec['goal'] == action.get('goal'):
            shown.append(reference)
    return PreparedReply(reply, tuple(dict.fromkeys(shown)), command_diagnostics(state))


def settle_for_sheet(reader, actor, player, engine, now):
    """Start and settle the owner's practices for the recommendation sheet about to be sent.

    Returns the charts rewarded at this score version. A sheet for any account
    other than the actor's own selected one changes nothing.
    """
    with reader.grant(actor) as grant:
        if grant.player_id != str(player):
            return frozenset()
        result = engine.execute(grant, now=now, validate=grant.verify)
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
        batches = defaultdict(list)
        for batch, action in prepared.shown:
            batches[batch].append(action)
        for batch, actions in batches.items():
            await _worker(grant.deliver, batch, actions)
        return True
    finally:
        await _worker(stack.close)
