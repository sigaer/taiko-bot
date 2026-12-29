"""Center-only 2026 annual report. All pages are frozen at first issue."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from time import perf_counter_ns
from zoneinfo import ZoneInfo

from nonebot import logger
from taiko_application.private_input import thaw

from taiko_bot.runtime.request_timing import count, phase, player_trace, record_queue, submit_timed
from ...authority import TinfoDenied, TinfoUnavailable
from ...summary_delivery import MAX_SUMMARY_DELIVERY_BYTES, encode_summary_jpeg, prepare_summary_image
from . import fields, store
from .player import clean_record, profile_fields


def generate(provider, private, number, *, on_report=None):
    from .image import render

    if private.current_failure:
        if private.current_failure.missing:
            raise fields.MissingProfile
        raise TinfoUnavailable
    with phase("profile.decode"):
        data = clean_record(thaw(private.current))
    now = datetime.now(ZoneInfo("Asia/Shanghai"))
    info = fields.ticket(data, number, now)
    activity = None
    if data.get("songs"):
        from .favorite import select_activity

        with phase("history.read"):
            history = provider.annual_history(private)
        count("snapshots", len(history))
        activity = select_activity(history, data, private.authorized_target.user_id, now)
        del history
    png = render(dict(data, profile=profile_fields(data)), info, activity, on_report)
    provider.verify(private)
    return png


def _prepare_image(provider, private, official, queued_at):
    record_queue("worker.wait", queued_at)
    # Pillow mutates encoder settings on save. Use an independent RGB copy while
    # the PNG is encoded; only the committed PNG persists after this request.
    jpeg = None
    with ThreadPoolExecutor(max_workers=1) as pool:
        def on_report(report):
            nonlocal jpeg
            if official and report.height > 900:
                jpeg = submit_timed(pool, "delivery.encode", encode_summary_jpeg, report.copy())

        png = store.get_or_issue(
            private.authorized_target,
            lambda number: generate(provider, private, number, on_report=on_report),
        )
        if jpeg is not None and len(png) > MAX_SUMMARY_DELIVERY_BYTES:
            return jpeg.result()
        with phase("delivery.encode"):
            return prepare_summary_image(png, official=official)


async def handle(matcher, event):
    from ... import entry

    platform = entry.helpers.get_platform_kind(event=event)
    with player_trace(platform, "taiko2026", journal=True, transport_id=getattr(event, "_taiko_trace", None)):
        await _handle(matcher, event)


async def _handle(matcher, event):
    from ... import entry, query_access

    try:
        with phase("access.prepare"):
            prepared = await query_access.prepare(
                matcher, event,
                merged_denial="taiko2026 不支持 u0 合并账号，请用 taiko2026 u1 或 taiko2026 u2 选择单个账号。",
            )
        if prepared is None:
            return
        provider, private, delivery = prepared
        try:
            image = await asyncio.to_thread(
                _prepare_image, provider, private, entry.helpers.is_qq_official_event(event), perf_counter_ns(),
            )
        except fields.MissingProfile:
            await entry.helpers._finish_text_reply(delivery, event, "请更新数据后使用~")
            return
        except (TinfoDenied, TinfoUnavailable):
            raise
        except Exception:
            count("generation.failed")
            logger.exception("taiko2026 boarding pass unavailable")
            await entry.helpers._finish_text_reply(delivery, event, "登机牌生成失败，请稍后再试。")
            return
        provider.verify(private)
        with phase("delivery.send"):
            await entry.helpers._finish_image_reply(delivery, event, image)
    except (TinfoDenied, TinfoUnavailable):
        await entry.helpers._finish_text_reply(matcher, event, "查不到呢，可能不给看哦~")
