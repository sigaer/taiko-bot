"""Optional dan celebration for the existing, authorized update reply."""
import logging

from taiko_bot.dan_grades import DAN_GRADE_NAMES, dojo_marks

logger = logging.getLogger(__name__)


def add_celebration(result, current):
    """Use the same committed snapshot as the update. Never read a later score."""
    promotion = result.get("danPromotion")
    if not result.get("ok") or not isinstance(promotion, dict) or not isinstance(current, dict):
        return
    grade = promotion.get("grade")
    if type(grade) is not int or grade not in DAN_GRADE_NAMES:
        return
    try:
        dojo = current.get("dojo")
        mark = dojo_marks(dojo).get(grade, 0) if isinstance(dojo, dict) else 0
        if not mark or promotion.get("gold") is not (mark >= 4):
            return
        from taiko_bot.runtime.paths import root
        from .image import render

        result["celebration"] = render(current["profile"], grade, mark, root() / "assets")
    except Exception as exc:
        logger.warning("Dan celebration unavailable (%s)", type(exc).__name__)


async def send_celebration(matcher, event, image, send_image_reply):
    """Send a standalone image without consuming the normal update response."""
    from nonebot.exception import MatcherException
    from ..authority import TinfoDenied, TinfoUnavailable
    from ..lifecycle_authority import delivery_for

    try:
        await send_image_reply(delivery_for(matcher), event, image,
                               markdown_image_name="dan-promotion", finish=False)
    except (TinfoDenied, TinfoUnavailable, MatcherException):
        raise
    except Exception as exc:
        # Never retry an ambiguous network failure or repeat the score mutation.
        logger.warning("Dan celebration delivery failed (%s)", type(exc).__name__)
