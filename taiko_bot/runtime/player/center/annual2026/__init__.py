"""Center-only 2026 annual report. All pages are frozen at first issue."""
import asyncio
from datetime import datetime
from zoneinfo import ZoneInfo

from nonebot import logger
from taiko_application.private_input import thaw

from ...authority import TinfoDenied, TinfoUnavailable
from ...summary_delivery import prepare_summary_image
from . import fields, store
from .player import clean_record, profile_fields


def generate(provider, private, number):
    from .image import render

    if private.current_failure:
        if private.current_failure.missing:
            raise fields.MissingProfile
        raise TinfoUnavailable
    data = clean_record(thaw(private.current))
    now = datetime.now(ZoneInfo("Asia/Shanghai"))
    info = fields.ticket(data, number, now)
    activity = None
    if data.get("songs"):
        from .favorite import select_activity
        activity = select_activity(
            provider.annual_history(private), data, private.authorized_target.user_id, now
        )
    png = render(dict(data, profile=profile_fields(data)), info, activity)
    provider.verify(private)
    return png


async def handle(matcher, event):
    from ... import entry, query_access

    try:
        prepared = await query_access.prepare(
            matcher, event,
            merged_denial="taiko2026 不支持 u0 合并账号，请用 taiko2026 u1 或 taiko2026 u2 选择单个账号。",
        )
        if prepared is None:
            return
        provider, private, delivery = prepared
        try:
            png = await asyncio.to_thread(
                store.get_or_issue, private.authorized_target,
                lambda number: generate(provider, private, number),
            )
            image = prepare_summary_image(png, official=entry.helpers.is_qq_official_event(event))
        except fields.MissingProfile:
            await entry.helpers._finish_text_reply(delivery, event, "请更新数据后使用~")
            return
        except (TinfoDenied, TinfoUnavailable):
            raise
        except Exception:
            logger.exception("taiko2026 boarding pass unavailable")
            await entry.helpers._finish_text_reply(delivery, event, "登机牌生成失败，请稍后再试。")
            return
        provider.verify(private)
        await entry.helpers._finish_image_reply(delivery, event, image)
    except (TinfoDenied, TinfoUnavailable):
        await entry.helpers._finish_text_reply(matcher, event, "查不到呢，可能不给看哦~")
