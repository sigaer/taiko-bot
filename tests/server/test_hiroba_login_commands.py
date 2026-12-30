import asyncio
import importlib.util
from pathlib import Path
import re
import sys
from types import SimpleNamespace

import nonebot
import pytest


@pytest.fixture
def commands(monkeypatch):
    messages, calls, patterns = [], [], []
    async def reply(matcher, event, text, **kwargs):
        messages.append(text)
    host = SimpleNamespace(taiko_rule=object(),
        _is_private_message_event=lambda event: event.private,
        _normalize_identity_key=lambda actor: actor,
        get_identity_key=lambda **kwargs: kwargs['event'].actor,
        extract_plain_text=lambda event: event.text,
        _finish_text_reply=reply)
    monkeypatch.setitem(sys.modules, 'taiko_bot.runtime.player.center.lifecycle_host', host)
    monkeypatch.setitem(sys.modules, 'taiko_bot.runtime.player.center.hiroba.native_binding',
                        SimpleNamespace(log_hiroba_failure=lambda *args: None))
    import taiko_bot.runtime.player.center as center
    monkeypatch.setattr(center, 'lifecycle_host', host, raising=False)
    matcher = SimpleNamespace(handle=lambda: lambda fn: fn)
    def register(pattern, **kwargs):
        patterns.append(re.compile(pattern, kwargs['flags']))
        return matcher
    monkeypatch.setattr(nonebot, 'on_regex', register)
    monkeypatch.setattr(nonebot, 'get_driver', lambda: SimpleNamespace(
        on_startup=lambda fn: fn, on_shutdown=lambda fn: fn))
    name = 'taiko_bot.runtime.player.center.hiroba_login_cluster'
    path = Path(__file__).parents[2] / 'taiko_bot/runtime/player/center/hiroba_login_cluster.py'
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.tests = SimpleNamespace(
        start=lambda actor: calls.append(('start', actor)) or 'waiting',
        submit=lambda actor, code: calls.append(('submit', actor, code)) or 'success',
        cancel=lambda actor: calls.append(('cancel', actor)) or 'cancelled')
    module.bandai_tests = SimpleNamespace(
        start=lambda actor, email, password: calls.append(('bandai-start', actor, email, password)) or 'portal-waiting',
        submit=lambda actor, code: calls.append(('bandai-submit', actor, code)) or 'portal-success',
        cancel=lambda actor: calls.append(('bandai-cancel', actor)) or 'portal-cancelled')
    return module, messages, calls, patterns[0]


@pytest.mark.parametrize('actor', ['onebot_v11:123', 'qq_official:openid'])
def test_private_command_sequence(commands, actor):
    module, messages, calls, pattern = commands
    for text in ('测试hiroba登录', 'hiroba验证码 123456', '取消hiroba登录'):
        assert pattern.fullmatch(text)
        asyncio.run(module.handle(SimpleNamespace(private=True, text=text, actor=actor)))
    assert calls == [('start', actor), ('submit', actor, '123456'), ('cancel', actor)]
    assert messages == ['waiting', 'success', 'cancelled']


def test_group_and_invalid_code_never_start_authentication(commands):
    module, messages, calls, pattern = commands
    asyncio.run(module.handle(SimpleNamespace(private=False, text='测试hiroba登录', actor='a')))
    asyncio.run(module.handle(SimpleNamespace(private=True, text='hiroba验证码 secret', actor='a')))
    assert not calls
    assert '私聊' in messages[0] and '6位数字' in messages[1]
    assert all('secret' not in text for text in messages)
    assert not pattern.fullmatch('123456')
    assert not pattern.fullmatch('绑定hiroba x@y.invalid pass')


@pytest.mark.parametrize('actor', ['onebot_v11:123', 'qq_official:openid'])
def test_new_bandai_account_keeps_password_case(commands, actor):
    module, messages, calls, pattern = commands
    for text in ('测试万代登录 QA@example.invalid MiXeD_123!', '万代验证码 123456', '取消万代登录'):
        assert pattern.fullmatch(text)
        asyncio.run(module.handle(SimpleNamespace(private=True, text=text, actor=actor)))
    assert calls == [('bandai-start', actor, 'QA@example.invalid', 'MiXeD_123!'),
                     ('bandai-submit', actor, '123456'), ('bandai-cancel', actor)]
    assert messages == ['portal-waiting', 'portal-success', 'portal-cancelled']


def test_bandai_missing_input_and_group_do_not_send_mail(commands):
    module, messages, calls, pattern = commands
    for text in ('测试万代登录', '测试万代登录 user@example.invalid', '万代验证码 abcdef'):
        assert pattern.fullmatch(text)
        asyncio.run(module.handle(SimpleNamespace(private=True, text=text, actor='a')))
    asyncio.run(module.handle(SimpleNamespace(private=False, text='测试万代登录 u@e.invalid private', actor='a')))
    assert not calls
    assert all('private' not in message for message in messages)


def test_failure_reply_does_not_echo_provider_secrets(commands):
    module, messages, calls, pattern = commands
    def fail(*args):
        raise RuntimeError('private-session-secret')
    module.bandai_tests.start = fail
    asyncio.run(module.handle(SimpleNamespace(private=True, text='测试万代登录 u@e.invalid MiXeD_123!', actor='a')))
    assert messages and '万代登录测试未完成' in messages[-1]
    assert 'private-session-secret' not in messages[-1] and 'MiXeD' not in messages[-1]
