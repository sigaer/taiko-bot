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
from taiko_bot.portfolio.presentation import parse_request, render, visible_actions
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


async def _send(matcher, event, private, message, receipt=None):
    transport = entry.AuthorizedDelivery(matcher, entry.create_provider(), private)
    try:
        await entry.helpers._finish_text_reply(transport, event, message, quick_actions=False)
    except FinishedException:
        if receipt:
            await asyncio.to_thread(receipt, timestamp=datetime.now(timezone.utc).isoformat())
        raise
    if receipt:
        await asyncio.to_thread(receipt, timestamp=datetime.now(timezone.utc).isoformat())


async def handle(request, private, provider, matcher, event, monitor):
    operation, page = request
    target = private.authorized_target
    owner = target.actor == target.principal
    player = target.user_id
    publication = provider.recommendation_publication
    if private.current_failure or not publication or provider.recommendation_observed_at is None:
        return await _send(matcher, event, private, '当前账号尚无可用于组合推荐的成绩版本。')
    if not owner and operation != 'query':
        return await _send(matcher, event, private, '换批和刷新请由该玩家本人操作。')

    root, userdata, songs = locations()
    batches = BatchStore(root, player)
    verify = partial(_verify_publication, private, publication)

    def load():
        current = thaw(private.current)
        if not owner:
            verify()
            return batches.current_page_data(publication['commitId'], digest(current), shelf(songs))
        catch_up(root, userdata, songs, player, through=publication['sequence'])
        return query(root, player, publication, current, songs, provider.recommendation_observed_at,
                     operation=operation, verify=verify)

    receipt = None
    try:
        batch = await asyncio.to_thread(load)
        if owner:
            monitor.enroll(player)
        if batch is None:
            message = '该玩家还没有可查看的当前推荐。'
        else:
            message = render(batch, page)
            verify()
            if owner:
                receipt = partial(batches.deliver, batch['batchId'], visible_actions(batch, page))
    except (OSError, ValueError, TypeError, KeyError, sqlite3.Error, PublicationError, subprocess.SubprocessError) as error:
        logger.warning('Recommendation batch unavailable: {}', type(error).__name__)
        message = '当前成绩的推荐材料暂不可用，请稍后重新查询。'
    await _send(matcher, event, private, message, receipt)
