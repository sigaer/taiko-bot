"""Shared transport-aware entry for the original taiko2025 summary image."""
from datetime import datetime

from nonebot import logger

from . import entry, query_access
from .summary_delivery import prepare_summary_image

SUMMARY_PATTERN = r"^/?taiko2025\s*$"


async def handle_summary(matcher, event, *, render_summary):
    try:
        prepared = await query_access.prepare(matcher, event, summary=True)
        if prepared is None:
            return
        provider, private, delivery = prepared
        try:
            updated = datetime.fromisoformat(provider.summary_utime)
            ready = updated.date() >= datetime(2026, 1, 3).date()
        except (AttributeError, TypeError, ValueError):
            ready = False
        if not ready:
            await entry.helpers._finish_text_reply(delivery, event, '请更新数据后使用~')
            return
        if entry.profile() == 'client' and not await query_access.ensure_assets(
            delivery, event, 'core-assets', 'cover-assets', 'dress-assets', 'nameplate-assets'
        ):
            return
        try:
            image = render_summary(provider, private)
            image = prepare_summary_image(image, official=entry.helpers.is_qq_official_event(event))
        except (entry.TinfoDenied, entry.TinfoUnavailable):
            raise
        except Exception:
            logger.exception('taiko2025 summary rendering failed')
            await entry.helpers._finish_text_reply(delivery, event, '查不到捏，怎么回事呢？')
            return
        await entry.helpers._finish_image_reply(delivery, event, image)
    except (entry.TinfoDenied, entry.TinfoUnavailable):
        await entry.helpers._finish_text_reply(matcher, event, '查不到呢，可能不给看哦~')
