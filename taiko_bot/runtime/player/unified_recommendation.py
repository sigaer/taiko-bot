"""Center-only candidate route within the existing authorized recommendation matcher."""
import asyncio
from datetime import datetime, timezone
from functools import partial
import os
from pathlib import Path
import sqlite3
import subprocess
from time import time

from nonebot import get_driver, logger
from nonebot.exception import FinishedException
from taiko_application.private_input import thaw
from taiko_store.publication import PublicationError

from taiko_bot.portfolio.acceptance import digest
from taiko_bot.portfolio.batch import BatchStore
from taiko_bot.portfolio.inputs import shelf
from taiko_bot.portfolio.monitor import PublicationMonitor
from taiko_bot.portfolio.presentation import parse_request, project_bot, project_settlement, render_image
from taiko_bot.portfolio.publications import catch_up
from taiko_bot.portfolio.service import query
from . import entry
from .recommendation_rotation import ContinueDelivery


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


def _settle_makina(actor, player, root, userdata, songs):
    """Settle existing goals and recover already acknowledged sheets only."""
    state = os.getenv('TAIKO_MAKINA_STATE')
    if not actor or not state or not Path(state).is_absolute():
        return ()
    from taiko_bot.makina.engine import GrowthEngine
    from taiko_bot.makina.native import NativeReader
    from taiko_bot.makina.service import settle_for_sheet

    try:
        reader = NativeReader(entry.create_provider(), userdata, songs, root, Path(state))
        return settle_for_sheet(reader, actor, player, GrowthEngine(Path(state) / 'growth.sqlite3'), int(time()))
    except Exception as error:
        logger.warning('Makina settlement skipped for this recommendation sheet: {}', type(error).__name__)
        return ()


def _prepare_makina(actor, player, root, userdata, songs, batch, ids):
    state = os.getenv('TAIKO_MAKINA_STATE')
    if not actor or not state or not Path(state).is_absolute():
        return None
    from taiko_bot.makina.native import NativeReader
    from taiko_bot.makina.sheet_delivery import prepare
    reader = NativeReader(entry.create_provider(), userdata, songs, root, Path(state))
    with reader.grant(actor) as grant:
        if grant.player_id != player:
            raise PermissionError('推荐账号已变化')
        return prepare(grant, batch, ids)


async def _send_sheet(transport, event, image, receipt):
    try:
        await entry.helpers._finish_image_reply(transport, event, image, markdown_image_name='recommendation')
    except FinishedException:
        # NoneBot raises this after a successful matcher.finish().
        if receipt:
            await asyncio.to_thread(receipt, timestamp=datetime.fromtimestamp(time(), timezone.utc).isoformat())
        raise
    if receipt:
        await asyncio.to_thread(receipt, timestamp=datetime.fromtimestamp(time(), timezone.utc).isoformat())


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
    try:
        actor = entry.helpers._normalize_identity_key(entry.helpers.get_identity_key(event=event)) if owner else None
    except Exception:
        actor = None

    def load():
        current = thaw(private.current)
        if not owner:
            verify()
            return batches.current_bot_display(publication['commitId'], digest(current), shelf(songs)), None
        catch_up(root, userdata, songs, player, through=publication['sequence'])
        batch = query(root, player, publication, current, songs, provider.recommendation_observed_at,
                      operation=operation, verify=verify)
        _settle_makina(actor, player, root, userdata, songs)
        return project_bot(batch), batch['batchId']

    if owner and operation == 'rotate':
        try:
            def previous_result():
                verify()
                current = thaw(private.current)
                catch_up(root, userdata, songs, player, through=publication['sequence'])
                paid = _settle_makina(actor, player, root, userdata, songs)
                rows = batches.settlement(current, publication['commitId'], shelf(songs), verify=verify)
                return project_settlement(rows, paid=paid)
            previous = await asyncio.to_thread(previous_result)
            previous_image = await asyncio.to_thread(render_image, previous)
            verify()
        except PermissionError:
            raise
        except (OSError, ValueError, TypeError, KeyError, sqlite3.Error, PublicationError, subprocess.SubprocessError) as error:
            logger.warning('Recommendation settlement unavailable: {}', type(error).__name__)
            return await send_text('上一轮推荐暂时无法结算，请稍后重试换一批。')
        transport = entry.AuthorizedDelivery(matcher, entry.create_provider(), private)
        # A failed/unknown first send stops here. No rotation or new delivery.
        await _send_sheet(ContinueDelivery(transport), event, previous_image, None)
    try:
        sheet, batch_id = await asyncio.to_thread(load)
        if owner:
            monitor.enroll(player)
        if sheet is not None:
            image = await asyncio.to_thread(render_image, sheet)
            verify()
    except PermissionError:
        raise
    except (OSError, ValueError, TypeError, KeyError, sqlite3.Error, PublicationError, subprocess.SubprocessError) as error:
        logger.warning('Recommendation batch unavailable: {}', type(error).__name__)
        return await send_text('当前成绩的推荐材料暂不可用，请稍后重新查询。')

    if sheet is None:
        return await send_text('该玩家还没有可查看的当前推荐。')

    context = await asyncio.to_thread(_prepare_makina, actor, player, root, userdata, songs,
                                      batch_id, sheet.action_ids) if batch_id else None

    def acknowledge(*, timestamp):
        # Persist the transport fact first. Recovery retries domain synchronization.
        batches.deliver(batch_id, sheet.action_ids, record_sheet=True, growth=context, timestamp=timestamp)
        verify()
        _settle_makina(actor, player, root, userdata, songs)

    receipt = acknowledge if batch_id else None
    transport = entry.AuthorizedDelivery(matcher, entry.create_provider(), private)
    await _send_sheet(transport, event, image, receipt)
