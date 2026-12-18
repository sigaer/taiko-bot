"""Official QQ message and group-setting payloads received by the live adapter."""
from copy import deepcopy

import pytest
from nonebot.adapters.qq.event import GroupRobotEvent, QQMessageEvent
from nonebot.adapters.qq.models.payload import Dispatch
from pydantic import ValidationError

from taiko_bot.runtime.qq_adapter import Adapter


def message(kind):
    data = dict(id="m", timestamp="2026-12-15T15:59:59Z", content="查歌", message_type=103,
                message_scene=dict(source="test", ext=["ref_msg_idx=r"]),
                msg_elements=[dict(message_type=1, msg_idx="r"),
                              dict(content="原始文字", msg_idx="s",
                                   attachments=[dict(content_type="image/png", url="https://example.invalid/i")])])
    if kind.startswith("GROUP_"):
        data.update(group_id="g", group_openid="group",
                    author=dict(id="a", member_openid="member", member_role="member", bot=False))
    else:
        data.update(author=dict(id="a", user_openid="friend"))
    return Dispatch(type=kind, data=data)


@pytest.mark.parametrize("kind", ["C2C_MESSAGE_CREATE", "GROUP_MESSAGE_CREATE", "GROUP_AT_MESSAGE_CREATE"])
def test_qq_command_with_incomplete_quoted_message(kind):
    raw = message(kind)
    before = deepcopy(raw.data)
    event = Adapter.payload_to_event(raw)
    assert isinstance(event, QQMessageEvent)
    assert event.get_user_id() == ("member" if kind.startswith("GROUP_") else "friend")
    assert event.get_message().extract_plain_text() == "查歌"
    first, second = event.msg_elements
    assert first.msg_idx == "r" and first.content == ""
    assert second.content == "原始文字"
    assert second.attachments[0].content_type == "image/png"
    assert raw.data == before
    del raw.data["author"]
    with pytest.raises(ValidationError):
        Adapter.payload_to_event(raw)


@pytest.mark.parametrize("kind,field,value", [
    ("GROUP_BOT_PROACTIVE_MSG_CHANGE", "allow_proactive_msg", True),
    ("GROUP_BOT_RECV_SCOPE_CHANGE", "recv_msg_setting", 2),
])
def test_group_settings_keep_operator_and_event_metadata(kind, field, value):
    data = dict(group_openid="group", op_member_openid="member", timestamp=1797350400, bot_openid="bot")
    data[field] = value
    event = Adapter.payload_to_event(Dispatch(type=kind, id="event", data=data))
    assert isinstance(event, GroupRobotEvent)
    assert event.get_event_name() == kind and event.get_type() == "notice"
    assert event.event_id == "event"
    assert event.get_user_id() == "member" and event.get_session_id() == "group_group_member"
    assert getattr(event, field) == value
