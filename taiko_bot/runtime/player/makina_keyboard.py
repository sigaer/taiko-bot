"""QQ command keyboards using the already installed adapter models."""
from nonebot.adapters.qq.models.common import (
    Action, Button, InlineKeyboard, InlineKeyboardRow, MessageKeyboard, Permission, RenderData,
)
from taiko_bot.makina.button_scope import split
from taiko_bot.makina.presentation.copy import unsupported_button
from taiko_bot.makina.presentation.safety import UnsafeCopy, check_visible, safe_name
from taiko_bot.makina.qq import parse

EXTERNAL = frozenset(('推荐歌曲', '推荐歌曲 换一批', 'taikoupdate', '更新hiroba'))


def _button(index, label, command):
    if not label or safe_name(label) != label or not command or safe_name(command) != command:
        raise UnsafeCopy('invalid keyboard text')
    if command not in EXTERNAL:
        parsed = parse(command)
        if (not parsed or parsed.page_name == '用法' or any(c in command for c in '@<>[]')
                or parsed.verb == 'r2.nickname' and parsed.preference != '默认'):
            raise UnsafeCopy('invalid keyboard command')
    tip = unsupported_button(split(command)[0])
    check_visible(tip)
    return Button(id=f'makina_{index}', render_data=RenderData(label=label, visited_label=label, style=1),
        action=Action(type=2, permission=Permission(type=2), data=command, enter=True, unsupport_tips=tip))


def build_keyboard(controls):
    if not controls:
        return None
    if len(controls) > 10:
        raise ValueError('Makina keyboard exceeds five two-button rows')
    check_visible('', controls)
    buttons = [_button(index, label, command) for index, (label, command) in enumerate(controls)]
    return MessageKeyboard(content=InlineKeyboard(rows=[InlineKeyboardRow(buttons=buttons[i:i + 2])
                          for i in range(0, len(buttons), 2)]))
