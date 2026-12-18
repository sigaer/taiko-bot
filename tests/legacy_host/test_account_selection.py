"""Request-scoped ``uN`` account argument for center player queries."""
from contextlib import contextmanager
from types import SimpleNamespace

import nonebot
import pytest

from taiko_bot.runtime.player.center import account_selector


class _Message:
    def __init__(self, text):
        self._text = text

    def extract_plain_text(self):
        return self._text

    def __str__(self):
        return self._text


class _Event:
    def __init__(self, text):
        self._message = _Message(text)

    def get_message(self):
        return self._message


@contextmanager
def _active_event(event):
    from nonebot.matcher import current_event
    token = current_event.set(event)
    try:
        yield event
    finally:
        current_event.reset(token)


@pytest.fixture(scope="module")
def player_modules():
    try:
        nonebot.get_driver()
    except ValueError:
        nonebot.init()
    nonebot.require("taiko_bot.runtime.player.entry")
    from taiko_bot.runtime.player import b30, entry, personal, progress, recommendation, scoring, trend
    from taiko_bot.runtime.player.center import helpers, query_cluster, tinfo_provider
    from taiko_bot.runtime.player.center.bot_binding_mutation import _Row
    return SimpleNamespace(
        b30=b30, entry=entry, personal=personal, progress=progress,
        recommendation=recommendation, scoring=scoring, trend=trend,
        helpers=helpers, query_cluster=query_cluster,
        tinfo_provider=tinfo_provider, Row=_Row,
    )


def test_account_argument_parser():
    assert account_selector.take_account_argument("u2 v1") == (2, "v1")
    assert account_selector.take_account_argument("U0") == (0, "")
    assert account_selector.take_account_argument("u2") == (2, "")
    assert account_selector.take_account_argument("u02 v1") == (None, "u02 v1")
    assert account_selector.take_account_argument("u2x") == (None, "u2x")


def test_b30_first_argument_selects_binding(player_modules):
    event = _Event("taikob20 u2 v1")
    match = player_modules.b30.extract_command(event)
    assert match is not None and match.group(2) == "v1"
    assert account_selector.get_slot(event) == 2


def test_trend_and_progress_preserve_shifted_arguments(player_modules):
    trend_event = _Event("taikotrend u3 v1")
    command = player_modules.trend.prepare(
        player_modules.entry.helpers.extract_plain_text(trend_event),
        False, trend_event,
    )
    assert command[1] == "v1"
    assert account_selector.get_slot(trend_event) == 3

    progress_event = _Event("6星进度 u2 2")
    match = player_modules.progress.extract_match(progress_event)
    assert match is not None and match.group("body") == "6星进度"
    assert match.group("page") == "2"
    assert account_selector.get_slot(progress_event) == 2


def test_personal_query_commands_select_binding(player_modules):
    cases = (
        ("我的小咚 u2", "my_don", 2, "我的小咚"),
        ("词云 u0", "tcloud", 0, "tcloud"),
        ("我的 u2 5不可 倒序", "song_metric_query", 2, "我的 5不可 倒序"),
    )
    for text, kind, expected_slot, cleaned in cases:
        event = _Event(text)
        player_modules.personal._record_account_selection(event, kind)
        assert account_selector.get_slot(event) == expected_slot
        if kind == "song_metric_query":
            assert player_modules.entry.helpers.extract_plain_text(event) == cleaned


def test_entry_and_recommendation_parse_selector(player_modules):
    parsed = player_modules.entry.parse_command("tinfo u2 红")
    assert parsed is not None and parsed[0] == 2 and parsed[1] == "红"
    assert player_modules.entry.parse_command("tinfo u2") is None

    event = _Event("taikorec u2 v2 手速")
    cleaned = player_modules.recommendation.extract_command_text(event)
    assert cleaned == "taikorec v2 手速"
    assert account_selector.get_slot(event) == 2


def test_center_scoring_and_summary_commands_select_binding(player_modules):
    estimate_event = _Event("估分 u2 里红")
    assert player_modules.scoring.extract_estimate_text(estimate_event) == "估分 里红"
    assert account_selector.get_slot(estimate_event) == 2

    summary_event = _Event("taiko2025 u0")
    player_modules.query_cluster.record_summary_account(summary_event)
    assert account_selector.get_slot(summary_event) == 0

    twso_event = _Event("查分 u2")
    player_modules.query_cluster.record_twso_account(twso_event)
    assert account_selector.get_slot(twso_event) == 2

    import re
    assert re.match(player_modules.query_cluster.CENTER_SUMMARY_PATTERN, "taiko2025 u2", re.I)
    assert re.match(player_modules.query_cluster.CENTER_TWSO_PATTERN, "查分 u1")


def test_regex_rules_accept_the_first_argument(player_modules):
    import re
    assert re.match(player_modules.personal.METRIC_QUERY_PATTERN, "我的 u2 5不可", re.I)
    progress_event = _Event("6星进度 u2")
    import asyncio
    assert asyncio.run(player_modules.progress.eligible(progress_event))
    assert asyncio.run(player_modules.entry.eligible(_Event("tinfo u2 红")))
    assert not asyncio.run(player_modules.entry.eligible(_Event("tinfo u2")))
    assert asyncio.run(player_modules.personal.don_eligible(_Event("我的小咚 u2")))


def _rows(player_modules, principal):
    Row = player_modules.Row
    return [
        Row(11, principal, "111", 1, 1, "wahlap", 1),
        Row(12, principal, "222", 2, 0, "wahlap", 1),
    ]


def test_provider_snapshot_uses_requested_slot(player_modules, monkeypatch):
    provider_module = player_modules.tinfo_provider
    principal = "onebot_v11:1"
    rows = _rows(player_modules, principal)
    monkeypatch.setattr(provider_module, "read_selection",
                        lambda factory, who: (rows, False, "observation"))
    event = _Event("taikob20 u2")
    account_selector.set_slot(event, 2)
    account_selector.set_target(event, principal)
    provider = provider_module.TinfoHostProvider(
        connection_factory=lambda: pytest.fail("unexpected SQL"),
        userdata_root="/tmp/unused",
    )
    with _active_event(event):
        selected_rows, entry, observation = provider._snapshot(principal, principal)
    assert observation == "observation"
    assert entry["current_slot"] == 2 and entry["current_index"] == 1
    assert [row.current for row in selected_rows] == [0, 1]


def test_provider_snapshot_only_overrides_the_query_target(player_modules, monkeypatch):
    provider_module = player_modules.tinfo_provider
    principal = "onebot_v11:1"
    rows = _rows(player_modules, principal)
    monkeypatch.setattr(provider_module, "read_selection",
                        lambda factory, who: (rows, False, "observation"))
    event = _Event("taikob20 u2")
    account_selector.set_slot(event, 2)
    account_selector.set_target(event, "onebot_v11:99")
    provider = provider_module.TinfoHostProvider(
        connection_factory=lambda: pytest.fail("unexpected SQL"),
        userdata_root="/tmp/unused",
    )
    with _active_event(event):
        _, entry, _ = provider._snapshot(principal, principal)
    assert entry["current_slot"] == 1 and entry["current_index"] == 0


def test_provider_snapshot_selects_merged_account(player_modules, monkeypatch):
    provider_module = player_modules.tinfo_provider
    principal = "onebot_v11:1"
    rows = _rows(player_modules, principal)
    monkeypatch.setattr(provider_module, "read_selection",
                        lambda factory, who: (rows, False, "observation"))
    event = _Event("taikob20 u0")
    account_selector.set_slot(event, 0)
    account_selector.set_target(event, principal)
    provider = provider_module.TinfoHostProvider(
        connection_factory=lambda: pytest.fail("unexpected SQL"),
        userdata_root="/tmp/unused",
    )
    with _active_event(event):
        _, entry, _ = provider._snapshot(principal, principal)
    assert entry["current_slot"] == 0


def test_provider_checks_visibility_of_requested_slot(player_modules, monkeypatch):
    from taiko_bot.runtime.player.authority import TinfoDenied
    provider_module = player_modules.tinfo_provider
    principal = "onebot_v11:2"
    Row = player_modules.Row
    rows = [
        Row(21, principal, "211", 1, 1, "wahlap", 1),
        Row(22, principal, "222", 2, 0, "wahlap", 0),
    ]
    monkeypatch.setattr(provider_module, "read_selection",
                        lambda factory, who: (rows, False, "observation"))
    provider = provider_module.TinfoHostProvider(
        connection_factory=lambda: pytest.fail("unexpected SQL"),
        userdata_root="/tmp/unused",
    )
    hidden = _Event("taikob20 u2")
    account_selector.set_slot(hidden, 2)
    account_selector.set_target(hidden, principal)
    with _active_event(hidden), pytest.raises(TinfoDenied):
        provider._snapshot("onebot_v11:1", principal)

    visible = _Event("taikob20 u1")
    account_selector.set_slot(visible, 1)
    account_selector.set_target(visible, principal)
    with _active_event(visible):
        _, entry, _ = provider._snapshot("onebot_v11:1", principal)
    assert entry["current_slot"] == 1


@pytest.mark.parametrize(("slot", "rows", "message"), [
    (3, 2, "没有 u3"),
    (0, 1, "u0"),
])
def test_provider_rejects_invalid_slot_before_reading_scores(
        player_modules, monkeypatch, tmp_path, slot, rows, message):
    from taiko_application.merged_bind import MergedBindError
    provider_module = player_modules.tinfo_provider
    principal = "onebot_v11:1"
    bindings = _rows(player_modules, principal)[:rows]
    monkeypatch.setattr(provider_module, "read_selection",
                        lambda factory, who: (bindings, False, "observation"))
    event = _Event("taikob20 u3")
    account_selector.set_slot(event, slot)
    account_selector.set_target(event, principal)
    provider = provider_module.TinfoHostProvider(
        connection_factory=lambda: pytest.fail("unexpected SQL"),
        userdata_root=tmp_path,
    )
    with _active_event(event):
        with pytest.raises(MergedBindError, match=message):
            provider.prepare(principal, principal)
        provider.verify_initial()


def test_resolve_identity_records_the_mentioned_query_target(player_modules, monkeypatch):
    helpers = player_modules.helpers
    event = _Event("taikob20 u2")
    account_selector.set_slot(event, 2)
    monkeypatch.setattr(helpers, "get_identity_key", lambda **kwargs: "onebot_v11:1")
    monkeypatch.setattr(helpers, "resolve_target_identity_key",
                        lambda **kwargs: "onebot_v11:2")
    principal, is_self = helpers._resolve_requested_identity_key(event)
    assert principal == "onebot_v11:2" and not is_self
    assert account_selector.get_target(event) == "onebot_v11:2"


def test_progress_worker_inherits_request_context():
    import asyncio
    from nonebot.matcher import current_event
    from taiko_bot.runtime.player.render_executor import RenderExecutor

    async def scenario():
        event = object()
        token = current_event.set(event)
        executor = RenderExecutor(1)
        try:
            assert await executor.run(lambda: current_event.get(None),
                                      inherit_context=True) is event
            assert await executor.run(lambda: current_event.get(None)) is None
        finally:
            await executor.shutdown()
            current_event.reset(token)

    asyncio.run(scenario())
