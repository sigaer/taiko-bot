"""Re-enter the text received from the installed QQ adapter. Synthetic endpoints only."""
from types import SimpleNamespace
from nonebot.exception import FinishedException
from qq_roundtrip import WireBot, event as dispatched, inbound
from taiko_bot.runtime.player import makina
from taiko_bot.runtime.player.center import helpers
from taiko_bot.makina.request_identity import conversation_key, platform_key


class Channel:
    def __init__(self, kind):
        self.kind = kind

    def event(self, text, serial):
        if self.kind == 'onebot':
            from test_r2c_transport_audit import _onebot
            event = _onebot(SimpleNamespace(now=1800000000), text, key=serial)
        else:
            event = dispatched(self.kind, text=text, key=f'review-{serial}')
        assert helpers.extract_plain_text(event) == text
        actor = helpers.get_identity_key(event=event)
        self.current = event
        return dict(qq_buttons=self.kind != 'onebot', bot_id='2', reference=inbound(event), conversation=conversation_key(event, actor),
                    request_key=platform_key(event, actor, text))

    async def post(self, reply, verify):
        if self.kind == 'onebot':
            from nonebot.adapters.onebot.v11 import Message
            self.buttons = []
            async def receive(message, **kwargs):
                self.body = Message(message).extract_plain_text()
                raise FinishedException
            await makina.send_verified(helpers, SimpleNamespace(finish=receive), self.current, reply.text, verify,
                                       controls=reply.controls, reply=reply)
            return
        bot = WireBot()
        result = await bot.deliver(self.current, reply, verify)
        (path, data), = bot.posts
        assert path == ('/v2/groups/room/messages' if self.kind == 'group' else '/v2/users/bound/messages')
        assert data['msg_id'] == self.current.id and (result.reference or not bot.keys)
        self.buttons = bot.keys
        return result


def selected(buttons, label, command):
    target = 'makina 主页' if command == 'makina' else command
    keys = [b for b in buttons if b[1] == target]
    if not keys:
        labels = (label, label.replace('加入', '已在清单 · '), '查' + command.split()[-1] + '候选')
        keys = [b for b in buttons if b[0] in labels]
    if len(keys) == 1:
        return keys[0]
    raise AssertionError((label, command, buttons))


async def navigate(room, sequence):
    for command in sequence:
        assert command in {cmd for _, cmd in room.channel.buttons}
        await room.say(command)


def route(command, buttons):
    from taiko_bot.makina.quick_actions import MENUS
    via = ['makina 更多'] if 'makina 更多' in {cmd for _, cmd in buttons} else []
    assert any(command.removeprefix('makina ') in group for group in MENUS.values()), (command, buttons)
    menu, = [name for name, group in MENUS.items() if command.removeprefix('makina ') in group]
    return [*via, 'makina ' + menu]
