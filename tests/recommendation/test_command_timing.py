"""The live recommendation command leaves one numeric timing line per request."""
import asyncio
import importlib.util
import json
import os
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import patch


def load_command(delivery):
    import taiko_bot.runtime.player
    root = Path(__file__).resolve().parents[2]
    matcher = SimpleNamespace(handle=lambda: lambda function: function)
    nonebot = ModuleType('nonebot')
    nonebot.on_regex = lambda *args, **kwargs: matcher
    nonebot.logger = SimpleNamespace(warning=lambda *args: None)
    log = ModuleType('nonebot.log')
    log.logger = SimpleNamespace(info=lambda *args: None)
    adapters = ModuleType('nonebot.adapters')
    adapters.Event = object
    matchers = ModuleType('nonebot.matcher')
    matchers.Matcher = object
    entry = ModuleType('taiko_bot.runtime.player.entry')
    entry.profile = lambda: 'center'
    entry.feature_on = lambda _: None
    entry.TinfoDenied = type('Denied', (Exception,), {})
    entry.TinfoUnavailable = entry.MergedBindError = type('Unavailable', (Exception,), {})
    private = SimpleNamespace(current={'songs': []}, current_failure=None,
                              authorized_target=SimpleNamespace(user_id='p'))
    entry.create_provider = lambda: SimpleNamespace(prepare=lambda *args: private, verify=lambda value: None)
    entry.AuthorizedDelivery = lambda *args: 'authorized-delivery'

    async def deliver(destination, event, result):
        delivery.append(result)

    entry.deliver = deliver
    entry.helpers = SimpleNamespace(
        _normalize_identity_key=lambda key: key, get_identity_key=lambda **kwargs: 'a',
        _resolve_requested_identity_key=lambda event: ('p', None), extract_plain_text=lambda event: event,
        get_platform_kind=lambda **kwargs: 'qq_official')
    modules = {'nonebot': nonebot, 'nonebot.log': log, 'nonebot.adapters': adapters,
               'nonebot.matcher': matchers, 'taiko_bot.runtime.player.entry': entry}
    stack = (patch.dict(sys.modules, modules), patch.dict(os.environ),
             patch.object(taiko_bot.runtime.player, 'entry', entry, create=True))
    for item in stack:
        item.start()
    # Import without the unified matcher; each test chooses the route itself.
    os.environ.pop('TAIKO_R21_STATE', None)
    spec = importlib.util.spec_from_file_location('taiko_bot.runtime.player.recommendation',
                                                  root / 'taiko_bot/runtime/player/recommendation.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module, stack


def run(module, text, request, *, unified):
    module.UNIFIED = object() if unified else None
    module.unified_recommendation = SimpleNamespace(parse_request=lambda text, aliases: None)
    with patch.object(module, 'parse', return_value=request), \
         patch.object(module, 'prepare_result', return_value='prepared'), \
         patch.object(module, 'execute_recommendation', return_value='image'):
        asyncio.run(module.taikorec_handle(None, text))


def timing_lines(capsys):
    return [json.loads(line.removeprefix('timing ')) for line in capsys.readouterr().out.splitlines()
            if line.startswith('timing ')]


def test_target_request_is_named_and_timed_without_changing_its_reply(capsys):
    delivery = []
    module, stack = load_command(delivery)
    try:
        run(module, '推荐歌曲 紫雅', SimpleNamespace(target_key='ziya'), unified=True)
        run(module, '推荐歌曲 综合', SimpleNamespace(target_key=None), unified=True)
    finally:
        for item in reversed(stack):
            item.stop()
    assert delivery == ['image', 'image']
    rows = timing_lines(capsys)
    assert [row['page'] for row in rows] == ['target:ziya', 'ordinary']
    assert all(row['status'] == 'completed' and 'recommendation.authorized_scores' in row['phases'] for row in rows)


def test_hosts_without_the_unified_command_print_no_timing_line(capsys):
    delivery = []
    module, stack = load_command(delivery)
    try:
        run(module, '推荐歌曲 综合', 'request', unified=False)
    finally:
        for item in reversed(stack):
            item.stop()
    assert delivery == ['image'] and timing_lines(capsys) == []
