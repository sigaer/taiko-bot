"""Center-only candidate route within the existing authorized recommendation matcher."""
import asyncio
from datetime import datetime, timezone
from functools import partial
import os
from pathlib import Path
import sqlite3
import subprocess

from nonebot import get_driver, logger
from nonebot.exception import FinishedException
from taiko_application.private_input import thaw
from taiko_store.publication import PublicationError

from taiko_bot.portfolio.acceptance import digest
from taiko_bot.portfolio.batch import BatchStore
from taiko_bot.portfolio.inputs import shelf
from taiko_bot.portfolio.monitor import PublicationMonitor
from taiko_bot.portfolio.presentation import parse_request, project_bot, render_image
from taiko_bot.portfolio.publications import catch_up
from taiko_bot.portfolio.service import query
from . import entry


def locations():
    center = Path(os.getenv('TAIKO_CENTER_ROOT', '/home/sigaer/taiko'))
    userdata = Path(os.getenv('TAIKO_USERDATA_DIR') or center / 'userdata')
    return Path(os.environ['TAIKO_R21_STATE']), userdata, center / 'songs'


def install():
    monitor = PublicationMonitor(*locations())
    get_driver().on_startup(monitor.start)
    get_driver().on_shutdown(monitor.close)
    return monitor


def _verify_publication(private, publication):
    # A cold calculation can outlive the provider's original authorization lease.
    provider = entry.create_provider()
    provider.verify(private)
    if digest(publication) != private.provenance.current_view:
        raise entry.TinfoUnavailable()
    target = private.authorized_target
    source = provider._store(target.user_id, merged=target.user_id not in target.members)
    with source.shared():
        if source.reader().publication != publication:
            raise entry.TinfoUnavailable()


async def _send_sheet(transport, event, image, receipt, *, controls=(), prefix_text=''):
    from .makina_keyboard import build_keyboard
    try:
        await entry.helpers._finish_image_reply(transport, event, image, markdown_image_name='recommendation',
                                                keyboard=build_keyboard(controls), prefix_text=prefix_text)
    except FinishedException:
        # NoneBot raises this after a successful matcher.finish().
        if receipt:
            await asyncio.to_thread(receipt, timestamp=datetime.now(timezone.utc).isoformat())
        raise
    if receipt:
        await asyncio.to_thread(receipt, timestamp=datetime.now(timezone.utc).isoformat())


async def handle(operation, private, provider, matcher, event, monitor):
    target = private.authorized_target
    owner = target.actor == target.principal
    player = target.user_id
    publication = provider.recommendation_publication

    def send_text(message):
        transport = entry.AuthorizedDelivery(matcher, entry.create_provider(), private)
        return entry.helpers._finish_text_reply(transport, event, message, quick_actions=False)

    if private.current_failure or not publication or provider.recommendation_observed_at is None:
        return await send_text('当前账号尚无可用于组合推荐的成绩版本。')
    if not owner and operation != 'query':
        return await send_text('换批请由该玩家本人操作。')

    root, userdata, songs = locations()
    batches = BatchStore(root, player)
    verify = partial(_verify_publication, private, publication)

    def load():
        current = thaw(private.current)
        if not owner:
            verify()
            return batches.current_bot_display(publication['commitId'], digest(current), shelf(songs)), None
        catch_up(root, userdata, songs, player, through=publication['sequence'])
        batch = query(root, player, publication, current, songs, provider.recommendation_observed_at,
                      operation=operation, verify=verify)
        return project_bot(batch), batch['batchId']

    try:
        sheet, batch_id = await asyncio.to_thread(load)
        if owner:
            monitor.enroll(player)
        if sheet is not None:
            image = await asyncio.to_thread(render_image, sheet)
            verify()
    except (OSError, ValueError, TypeError, KeyError, sqlite3.Error, PublicationError, subprocess.SubprocessError) as error:
        logger.warning('Recommendation batch unavailable: {}', type(error).__name__)
        return await send_text('当前成绩的推荐材料暂不可用，请稍后重新查询。')

    if sheet is None:
        return await send_text('该玩家还没有可查看的当前推荐。')

    receipt = partial(batches.deliver, batch_id, sheet.action_ids) if batch_id else None
    transport = entry.AuthorizedDelivery(matcher, entry.create_provider(), private)
    from taiko_bot.makina.controls import RECOMMENDATION
    enabled = owner and os.getenv('TAIKO_MAKINA_STATE')
    prefix_text = ''
    if enabled:
        from taiko_bot.makina.recommendation_status import summary
        prefix_text = await asyncio.to_thread(summary, enabled, player, sheet.action_ids)
    await _send_sheet(transport, event, image, receipt,
                     controls=RECOMMENDATION if enabled else (), prefix_text=prefix_text)
