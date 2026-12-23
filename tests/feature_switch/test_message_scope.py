"""Every command rule asks about the same message; the switches are read once for it."""
import asyncio
from types import SimpleNamespace

import pytest


@pytest.fixture
def switches(monkeypatch):
    from da2 import control_switch
    from feature_handler import message_scope

    state = SimpleNamespace(flags={}, groups={}, reads=[])
    monkeypatch.setenv("TAIKO_DA2_RUN_ID", "run")
    monkeypatch.setattr(control_switch, "flags", lambda group: state.reads.append(group) or dict(state.flags))
    monkeypatch.setattr(control_switch, "whitelist", lambda: state.reads.append("whitelist") or dict(state.groups))
    monkeypatch.setattr(control_switch, "apply", lambda group, name, on: state.flags.update({name: on}) or True)
    message_scope._recent.clear()
    yield state
    message_scope._recent.clear()


def event(group="123"):
    return SimpleNamespace(group_id=group, self_id="9")


def ask(current, feature="taiko"):
    from feature_handler.feature_handler import feature_on

    checker = next(iter(feature_on(feature).checkers)).call
    return asyncio.run(checker(current))


def test_rules_of_one_message_share_one_read(switches):
    message = event()
    assert all(ask(message, f"command{index}") for index in range(40))
    assert switches.reads == ["whitelist", "onebot_v11:123"]


def test_the_next_message_sees_a_change_from_elsewhere(switches):
    assert ask(event())
    switches.flags["taiko"] = False
    assert not ask(event())
    switches.groups["9"] = frozenset({"456"})
    switches.flags["taiko"] = True
    assert not ask(event("123")) and ask(event("456"))


def test_a_switch_changed_by_this_message_applies_to_its_later_rules(switches):
    from feature_handler.feature_handler import apply_switch

    message = event()
    assert ask(message)
    assert apply_switch("123", "taiko", False)
    assert not ask(message)


def test_a_failed_read_is_not_kept(switches, monkeypatch):
    from da2 import control_switch

    message = event()
    with monkeypatch.context() as broken:
        broken.setattr(control_switch, "whitelist", lambda: 1 / 0)
        with pytest.raises(ZeroDivisionError):
            ask(message)
    assert ask(message)


def test_calls_outside_a_message_always_read(switches):
    from feature_handler.feature_handler import get_feature

    assert get_feature("123", "taiko") is None
    switches.flags["taiko"] = False
    assert get_feature("123", "taiko") is False


def test_old_messages_are_dropped(switches):
    from feature_handler import message_scope

    for _ in range(100):
        ask(event())
    assert len(message_scope._recent) == message_scope._LIMIT
