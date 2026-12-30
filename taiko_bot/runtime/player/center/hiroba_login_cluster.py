"""Explicit private-message login test commands for the native center Bot."""
import asyncio
import re

from nonebot import get_driver, on_regex
from nonebot.adapters import Event

from . import lifecycle_host as host
from .hiroba.login_test import LoginTests

tests = LoginTests()
command = on_regex(r'^(测试hiroba登录|hiroba验证码(?:\s+\S+)?|取消hiroba登录)\s*$',
                   flags=re.IGNORECASE, rule=host.taiko_rule)


@command.handle()
async def handle(event: Event):
    if not host._is_private_message_event(event):
        await host._finish_text_reply(command, event, '请私聊使用 Hiroba 登录测试。', quick_actions=False)
        return
    from .qq_address import qq_reply_address_valid
    if not qq_reply_address_valid(event):
        return
    actor = host._normalize_identity_key(host.get_identity_key(event=event))
    if not actor:
        return
    text = host.extract_plain_text(event).strip().lower()
    try:
        if text == '测试hiroba登录':
            message = await asyncio.to_thread(tests.start, actor)
        elif text == '取消hiroba登录':
            message = tests.cancel(actor)
        else:
            code = text.split(maxsplit=1)[1] if len(text.split(maxsplit=1)) == 2 else ''
            if not re.fullmatch(r'[0-9]{6}', code):
                message = '请使用“hiroba验证码 6位数字”，并先发送“测试hiroba登录”。'
            else:
                message = await asyncio.to_thread(tests.submit, actor, code)
    except Exception as error:
        from .hiroba.native_binding import log_hiroba_failure
        log_hiroba_failure('login-test', error)
        message = 'Hiroba 登录测试未完成，请确认当前绑定和个人凭据后重试。'
    await host._finish_text_reply(command, event, message, quick_actions=False)


cleanup_task = None


@get_driver().on_startup
async def start_cleanup():
    global cleanup_task

    async def clean():
        while True:
            await asyncio.sleep(30)
            tests.cleanup()

    cleanup_task = asyncio.create_task(clean())


@get_driver().on_shutdown
async def stop_cleanup():
    if cleanup_task:
        cleanup_task.cancel()
        try:
            await cleanup_task
        except asyncio.CancelledError:
            pass
    tests.close()
