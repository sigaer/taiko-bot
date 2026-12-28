"""Center-only candidate route within the existing authorized recommendation matcher."""
import asyncio
from datetime import datetime, timezone
from functools import partial
import os
from pathlib import Path
import sqlite3
import subprocess
from time import time
from weakref import WeakValueDictionary

from nonebot import get_driver, logger
from nonebot.exception import FinishedException
from taiko_application.private_input import thaw
from taiko_store.publication import PublicationError

from taiko_bot.practice_status import current_values
from taiko_bot.portfolio.acceptance import digest
from taiko_bot.portfolio.batch import BatchStore
from taiko_bot.portfolio.monitor import PublicationMonitor
from taiko_bot.portfolio.presentation import (
    named, parse_request as parse_request, player_name, project_bot, project_held, render_image,
)
from taiko_bot.portfolio.publications import catch_up
from taiko_bot.portfolio.service import interactive, query
from ..request_timing import measured, phase
from taiko_bot.makina.native import NativeReadError
from . import entry
from .recommendation_rotation import ContinueDelivery


_OWNER_LOCKS = WeakValueDictionary()


def locations():
    center = Path(os.getenv('TAIKO_CENTER_ROOT', '/home/sigaer/taiko'))
    userdata = Path(os.getenv('TAIKO_USERDATA_DIR') or center / 'userdata')
    return Path(os.environ['TAIKO_R21_STATE']), userdata, center / 'songs'


def has_held_sheet(player):
    if not _makina_state(player):
        return False
    root, _, _ = locations()
    return BatchStore(root, player).held_receipt(growth=False) is not None


def install():
    monitor = PublicationMonitor(*locations())
    get_driver().on_startup(monitor.start)
    get_driver().on_shutdown(monitor.close)
    return monitor


@measured("recommendation.verify_publication")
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


def _makina_state(actor):
    state = os.getenv('TAIKO_MAKINA_STATE')
    return Path(state) if actor and state and Path(state).is_absolute() else None


def _makina_reader(root, userdata, songs, state):
    from taiko_bot.makina.native import NativeReader
    return NativeReader(entry.create_provider(), userdata, songs, root, state)


@measured("recommendation.settlement")
def _settle_makina(actor, player, root, userdata, songs):
    from taiko_bot.makina.engine import GrowthEngine
    from taiko_bot.makina.service import settle_for_sheet
    state = _makina_state(actor)
    if state is None:
        return ()
    reader = _makina_reader(root, userdata, songs, state)
    return settle_for_sheet(reader, actor, player, GrowthEngine(state / 'growth.sqlite3'), int(time()))


@measured("recommendation.sync_delivery")
def _sync_makina(actor, player, root, userdata, songs):
    from taiko_bot.makina.engine import GrowthEngine
    from taiko_bot.makina.service import sync_sheet_delivery
    state = _makina_state(actor)
    if state is None:
        return
    reader = _makina_reader(root, userdata, songs, state)
    sync_sheet_delivery(reader, actor, player, GrowthEngine(state / 'growth.sqlite3'), int(time()))


def _visible_scores(private, held):
    # A visitor's grant covers the published scores; weekly reward records
    # are private to the owner. Keep causality unknown without a native grant.
    from taiko_bot.portfolio.outcomes import observe
    observations = observe(private.current, {a['chart_id'] for a in held['displayActions']}, require_unique=True)
    target = private.authorized_target
    if target.user_id not in target.members:
        # The provider has verified this exact merged publication and its members.
        # These are personal standings, never evidence of a play or a weekly reward.
        authorized = {chart: item for chart, item in observations.items()
                      if item['source'] == 'merged-bind' and item['topology'] == sorted(target.members)}
    else:
        authorized = {chart: item for chart, item in observations.items()
                      if item['sourceAccount'] == target.user_id and not item['topology']
                      and item['source'] == 'wahlap'}
    return current_values([a for a in held['displayActions'] if a['chart_id'] in authorized], authorized)


@measured("recommendation.held_progress")
def _held_progress(actor, player, root, userdata, songs, held):
    """The held goals' standing, and the player's name from the same authorized read."""
    state = _makina_state(actor)
    if state is None:
        return {}, ''
    from taiko_bot.makina.held_progress import read
    reader = _makina_reader(root, userdata, songs, state)
    with reader.grant(actor) as grant:
        grant.verify(player)
        name = player_name(grant.current)
        facts = read(grant, state / 'growth.sqlite3', held['batchId'],
                     [a['actionId'] for a in held['displayActions']], int(time()))
        # Old deliveries can predate domain receipts. Their standing comes from
        # the authorized current score; no completion fact or reward is inferred.
        missing = [a for a in held['displayActions'] if a['actionId'] not in facts]
        if missing:
            from taiko_bot.makina.evidence import _complete_counters, capture_many
            observed = capture_many(grant, {a['chart_id'] for a in missing})
            values = current_values([a for a in missing if _complete_counters(observed[a['chart_id']])], observed)
            for action in missing:
                key = action['actionId']
                facts[key] = dict(values.get(key, {}), display_only=True)
        return facts, name


def _prepare_makina(actor, player, root, userdata, songs, batch, ids):
    state = _makina_state(actor)
    if state is None:
        return None
    from taiko_bot.makina.sheet_delivery import prepare
    reader = _makina_reader(root, userdata, songs, state)
    with reader.grant(actor) as grant:
        if grant.player_id != player:
            raise PermissionError('推荐账号已变化')
        return prepare(grant, batch, ids)


async def _send_sheet(transport, event, image, receipt):
    try:
        with phase("recommendation.publish_and_send"):
            options = {}
            if receipt and _makina_state(True):
                from .center.qq_address import is_qq_official_event
                if is_qq_official_event(event):
                    from .makina_keyboard import build_keyboard
                    options['keyboard'] = build_keyboard((('查看原目标', 'makina 适用目标'),
                        ('换批与偏好', 'makina 偏好'), ('练习清单', 'makina 清单'), ('返回主页', 'makina 主页')))
            await entry.helpers._finish_image_reply(transport, event, image, markdown_image_name='recommendation', **options)
    except FinishedException:
        # NoneBot raises this after a successful matcher.finish().
        if receipt:
            await asyncio.to_thread(receipt, timestamp=datetime.fromtimestamp(time(), timezone.utc).isoformat())
        raise
    if receipt:
        await asyncio.to_thread(receipt, timestamp=datetime.fromtimestamp(time(), timezone.utc).isoformat())


async def handle(operation, private, provider, matcher, event, monitor, *, reserve=None):
    target = private.authorized_target
    if target.actor == target.principal:
        # Span both transport acknowledgements so two initial views or rotations
        # cannot race the same account's held sheet in the running Bot.
        lock = _OWNER_LOCKS.setdefault(target.user_id, asyncio.Lock())
        async with lock:
            if reserve:
                from taiko_bot.makina.service import _worker
                await _worker(reserve)
            return await _handle(operation, private, provider, matcher, event, monitor)
    return await _handle(operation, private, provider, matcher, event, monitor)


async def _handle(operation, private, provider, matcher, event, monitor):
    target = private.authorized_target
    owner = target.actor == target.principal
    player = target.user_id
    publication = provider.recommendation_publication

    def send_text(message):
        transport = entry.AuthorizedDelivery(matcher, entry.create_provider(), private)
        return entry.helpers._finish_text_reply(transport, event, message, quick_actions=False)

    if private.current_failure or not publication:
        return await send_text('暂时无法读取当前成绩，请稍后重试。')
    if not owner and operation != 'query':
        return await send_text('换批请由该玩家本人操作。')

    root, userdata, songs = locations()
    batches = BatchStore(root, player)
    verify = partial(_verify_publication, private, publication)
    # Makina records rewards for an individual game account. A u0 sheet uses
    # the same score lease and delivery receipt without impersonating a member.
    actor = target.actor if owner and player in target.members else None

    def progress(held):
        if _makina_state(actor):
            return _held_progress(actor, player, root, userdata, songs, held)
        return _visible_scores(private, held), player_name(private.current)

    previous_families = frozenset()

    @measured("recommendation.load")
    def load():
        verify()
        if operation == 'query':
            with phase("recommendation.restore_sheet"):
                held = batches.held_sheet()
            if held is not None:
                facts, name = progress(held)
                return named(project_held(held, facts), name), None
        if not owner:
            return None, None
        if private.current is None or provider.recommendation_observed_at is None:
            raise ValueError('missing scores for new sheet')
        current = thaw(private.current)
        # The player is waiting: any cold build here goes ahead of background catch-up.
        with interactive():
            catch_up(root, userdata, songs, player, through=publication['sequence'])
            batch = query(root, player, publication, current, songs, provider.recommendation_observed_at,
                          operation=operation, verify=verify, previous_families=previous_families)
        return named(project_bot(batch), player_name(current)), batch['batchId']

    if owner and operation == 'rotate':
        try:
            def previous_result():
                verify()
                held = batches.held_sheet() or dict(displayActions=[])
                paid = _settle_makina(actor, player, root, userdata, songs)
                facts = progress(held)[0] if held['displayActions'] else {}
                return (named(project_held(held, facts, paid=paid, settlement=True), player_name(private.current)),
                        frozenset(action['family'] for action in held['displayActions']))
            previous, previous_families = await asyncio.to_thread(previous_result)
            with phase("recommendation.render"):
                previous_image = await asyncio.to_thread(render_image, previous)
            verify()
        except PermissionError:
            raise
        except (OSError, ValueError, TypeError, KeyError, sqlite3.Error, NativeReadError, PublicationError, subprocess.SubprocessError) as error:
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
            with phase("recommendation.render"):
                image = await asyncio.to_thread(render_image, sheet)
            verify()
    except PermissionError:
        raise
    except (OSError, ValueError, TypeError, KeyError, sqlite3.Error, NativeReadError, PublicationError, subprocess.SubprocessError) as error:
        logger.warning('Recommendation batch unavailable: {}', type(error).__name__)
        return await send_text('推荐单暂时无法生成，请稍后重试。')

    if sheet is None:
        return await send_text('该玩家还没有可查看的当前推荐。')

    from taiko_bot.makina.visits import platform_key
    request_key = platform_key(event, actor, '推荐歌曲') if actor else ''
    context = None
    if batch_id:
        try:
            context = await asyncio.to_thread(_prepare_makina, actor, player, root, userdata, songs,
                                              batch_id, sheet.action_ids)
            if context is not None:
                context['request_key'] = request_key
            verify()
        except (ValueError, NativeReadError, sqlite3.Error, PublicationError):
            return await send_text('当前推荐的授权或成绩已变化，请重新查询。')

    def acknowledge(*, timestamp):
        # Persist the transport fact first. Recovery retries domain synchronization.
        batches.deliver(batch_id, sheet.action_ids, record_sheet=True, growth=context, timestamp=timestamp)
        if operation == 'rotate':
            from taiko_bot.makina.button_metrics import mark
            mark(rotation='delivered', sent=1, committed=1)
        verify()
        if context is not None:
            try:
                _sync_makina(actor, player, root, userdata, songs)
            except Exception as error:
                logger.warning('Makina will recover acknowledged recommendation sheet: {}', type(error).__name__)

    def acknowledge_held(*, timestamp):
        from taiko_bot.makina.ledger import Ledger
        from taiko_bot.makina.visits import held_sheet
        try:
            state = _makina_state(actor)
            if state is not None and any(section.cards for section in sheet.sections):
                held_sheet(Ledger(state / 'growth.sqlite3'), player, request_key,
                           int(datetime.fromisoformat(timestamp).timestamp()), verify)
        except Exception as error:
            # A missing metric must not trigger a second recommendation.
            logger.warning('Makina held view unavailable: {}', type(error).__name__)

    receipt = acknowledge if batch_id else (acknowledge_held if actor and operation == 'query' else None)
    transport = entry.AuthorizedDelivery(matcher, entry.create_provider(), private)
    await _send_sheet(transport, event, image, receipt)
