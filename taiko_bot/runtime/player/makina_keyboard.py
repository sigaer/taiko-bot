"""QQ command keyboards using the already installed adapter models."""
from nonebot.adapters.qq.models.common import (
    Action, Button, InlineKeyboard, InlineKeyboardRow, MessageKeyboard, Permission, RenderData,
)
from taiko_bot.makina.interaction import EXTERNAL, plan, wire  # noqa: F401
from taiko_bot.makina.presentation.copy import unsupported_button
from taiko_bot.makina.presentation.safety import check_visible


def _button(index, label, command):
    from taiko_bot.makina.card_choices import requires_reply
    bound = requires_reply(command)
    tip = '请使用支持引用按钮的新版 QQ 操作原卡。' if bound else unsupported_button(command)
    check_visible(tip)
    return Button(id=f'makina_{index}', render_data=RenderData(label=label, visited_label=label, style=1),
        action=Action(type=2, permission=Permission(type=2), data=command, reply=bound, enter=True, unsupport_tips=tip))


def build_keyboard(controls, *, issued=None):
    if issued is not None:
        controls = wire(issued)
    if not controls:
        return None
    if len(controls) > 10:
        raise ValueError('Makina keyboard exceeds five two-button rows')
    if issued is None:
        controls, _ = plan(controls)
    buttons = [_button(index, label, command) for index, (label, command) in enumerate(controls)]
    return MessageKeyboard(content=InlineKeyboard(rows=[InlineKeyboardRow(buttons=buttons[i:i + 2])
                          for i in range(0, len(buttons), 2)]))
