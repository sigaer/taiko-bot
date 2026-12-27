"""Normalize QQ dispatches before the existing event handlers run."""
from nonebot.adapters.qq import Adapter as BaseAdapter
from nonebot.adapters.qq.event import EVENT_CLASSES, GroupMessageCreateEvent, GroupRobotEvent, QQMessageEvent
from nonebot.compat import type_validate_python

from .request_timing import event_dispatch


def group_cards(data):
    """Group nicknames by openid. The adapter models drop this field."""
    people = [data.get("author"), *(data.get("mentions") or [])]
    return {p["member_openid"]: p["member_nickname"] for p in people
            if isinstance(p, dict) and p.get("member_openid") and p.get("member_nickname")}


class Adapter(BaseAdapter):
    async def request(self, setup):
        from .qq_reference import observe
        response = await super().request(setup)
        observe(setup, response)
        return response

    @staticmethod
    def payload_to_event(payload):
        event = Adapter._payload_to_event(payload)
        if isinstance(event, GroupMessageCreateEvent):
            object.__setattr__(event, "_taiko_cards", group_cards(payload.data))
        return event

    @staticmethod
    def _payload_to_event(payload):
        event_type = EVENT_CLASSES.get(payload.type)
        data = payload.data
        if isinstance(data, dict):
            if event_type is None and payload.type in ("GROUP_BOT_PROACTIVE_MSG_CHANGE", "GROUP_BOT_RECV_SCOPE_CHANGE"):
                event = type_validate_python(GroupRobotEvent, {"event_id": payload.id, **data})
                event.__type__ = payload.type
                return event

            # QQ can send only a reference index and message type for a quote.
            # Keep the incoming command, attachments and identity validation intact.
            quotes = data.get("msg_elements")
            if event_type and issubclass(event_type, QQMessageEvent) and isinstance(quotes, list):
                elements = [{"content": "", **q} if isinstance(q, dict) else q for q in quotes]
                return type_validate_python(event_type, {"event_id": payload.id, **data, "msg_elements": elements})
        return BaseAdapter.payload_to_event(payload)

    def dispatch_event(self, bot, payload):
        with event_dispatch("qq_adapter_dispatch"):
            return super().dispatch_event(bot, payload)
