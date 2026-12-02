"""One QQ request owns one native grant, transaction and delivery receipt."""
import asyncio
from collections import defaultdict
from contextlib import ExitStack
from dataclasses import replace
from time import time

from .qq import Command, HELP, PAGE_SIZE, parse, render
from .controls import HOME, controls_for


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
                           validate=grant.verify, page=command.page, page_size=PAGE_SIZE)
    visible = set()
    if command.page_name in ('任务', '委托', '详情'):
        visible = {(action['batchId'], action['actionId']) for action in grant.actions()}
    return replace(render(command, state, visible), controls=controls_for(command, state))


async def handle_text(actor, text, reader, engine, send, *, clock=time):
    """send(text, verify) returns only on confirmed delivery, raises on failed/unknown delivery."""
    command = parse(text)
    if command is None:
        return False
    if command.page_name in ('用法', '帮助'):
        await send(HELP, None, controls=HOME)
        return True
    stack = ExitStack()
    try:
        grant = await _worker(stack.enter_context, reader.grant(actor))
        reply = await _worker(_prepare, engine, grant, command, int(clock()))
        await _worker(grant.verify)
        await send(reply.text, grant.verify, controls=reply.controls)
        batches = defaultdict(list)
        for batch, action in reply.shown:
            batches[batch].append(action)
        for batch, actions in batches.items():
            await _worker(grant.deliver, batch, actions)
        return True
    finally:
        await _worker(stack.close)
