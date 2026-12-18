"""Normalize QQ dispatches before the existing event handlers run."""
from nonebot.adapters.qq import Adapter as BaseAdapter
from nonebot.adapters.qq.event import EVENT_CLASSES, GroupRobotEvent, QQMessageEvent
from nonebot.compat import type_validate_python

from .request_timing import event_dispatch


class Adapter(BaseAdapter):
    @staticmethod
    def payload_to_event(payload):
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
