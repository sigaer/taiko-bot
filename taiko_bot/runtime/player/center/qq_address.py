"""SDK event type and recipient checks shared with the maintenance listener."""
from typing import Any


def _event_module_name(event: Any) -> str:
    return str(getattr(event.__class__, "__module__", "") or "")


def is_onebot_v11_event(event: Any) -> bool:
    return _event_module_name(event).startswith("nonebot.adapters.onebot.v11")


def is_qq_official_event(event: Any) -> bool:
    module_name = _event_module_name(event)
    return module_name.startswith("nonebot.adapters.qq") or hasattr(
        event, "group_openid"
    )


def qq_reply_address_valid(event: Any) -> bool:
    """Reject missing addresses and SDK recipient/actor disagreement before a private reply."""
    if not is_qq_official_event(event):
        return True
    from nonebot.adapters.qq.event import C2CMessageCreateEvent, GroupMessageCreateEvent
    if isinstance(event, C2CMessageCreateEvent):
        # The installed adapter sends the passive reply to author.id,
        # whereas get_user_id() authenticates author.user_openid.
        user = getattr(event.author, 'user_openid', None)
        return bool(user and user.strip() == user and user == event.author.id == event.get_user_id())
    if isinstance(event, GroupMessageCreateEvent):
        group = getattr(event, 'group_openid', None)
        return bool(group and group.strip() == group)
    return True
