"""Second-pass native binding, transport and receipt probes on a disposable PostgreSQL run."""
import asyncio
import os
from types import SimpleNamespace
from unittest.mock import patch
from weakref import WeakValueDictionary

import pytest
from test_growth_postgres import _reject_legacy, db, world  # noqa: F401
from test_makina_r2c_audit import ONE, QQ, begin, bind, publish, sql

pytestmark = [pytest.mark.usefixtures('score_contracts'), pytest.mark.skipif(
    not os.getenv('DA2_TEST_SOCKET'), reason='requires private DA2 test cluster')]


def _ask(w, actor, command, key, accepted=None):
    from taiko_bot.makina import service, visits
    event = (SimpleNamespace(group_openid='lab', id=key) if actor == QQ
             else SimpleNamespace(group_id='lab', message_id=key))
    replies = []

    async def receive(reply, verify):
        verify()
        replies.append(reply)
        if accepted:
            accepted(reply)

    assert asyncio.run(service.handle_text(
        actor, command, w.fx.reader, w.engine, None, send_rendered=receive,
        request_key=visits.platform_key(event, actor, command), conversation=visits.conversation_key(event, actor),
        clock=lambda: w.now))
    assert len(replies) <= 1
    return replies[0] if replies else None


def _worker():
    from taiko_bot.makina import service
    return patch.multiple(service, _UNSAVED={}, _PLAYER_LOCKS=WeakValueDictionary(), _ACTOR_LOCKS=WeakValueDictionary())


def _visibility(actor, value):
    from taiko_bot.runtime.player.center.bot_binding_mutation import mutate_bot_binding
    mutate_bot_binding(actor, 'visibility', value=value, connection_factory=_reject_legacy)


def _prepare(world):
    w = begin(world)
    publish(w, 3, score=880000)
    _ask(w, ONE, 'makina 结算', 'practice')
    assert sql(w, 'SELECT COUNT(slot) FROM weekly_reward_opportunity') == [(1,)]
    bind(w, QQ)
    return w


def _lost_ack(operation):
    from psycopg2 import OperationalError
    from taiko_bot.makina import service, visits
    write = visits.write

    def rollback(*args, **kwargs):
        write(*args, **kwargs)
        raise OperationalError('synthetic interruption before COMMIT')

    with patch.object(visits, 'write', rollback):
        result = operation()
    assert not service._UNSAVED
    return result


def _queue(w):
    return sql(w, 'SELECT value FROM makina_setting WHERE name LIKE ?', 'visit.retry.%')


@pytest.mark.parametrize('actor', [ONE, QQ])
def test_unbound_group_read_cannot_become_a_bound_reply_after_restart(world, actor):  # noqa: F811
    from taiko_bot.makina.native import NativeReadError
    w = _prepare(world)
    bind(w, actor, 'remove')
    commands = ('makina 个人回忆', 'makina 结算', 'makina 回信', 'makina 共同经历')
    for text in commands:
        with pytest.raises(NativeReadError):
            _ask(w, actor, text, 'before')
    bind(w, actor)
    with _worker():
        before = sql(w, 'SELECT * FROM makina_visit')
        for text in commands:
            assert _ask(w, actor, text, 'before') is None
        assert sql(w, 'SELECT * FROM makina_visit') == before
        assert _ask(w, actor, commands[0], 'after').card
    assert not w.path.exists()


def test_replayed_message_after_changed_binding_cannot_resend_a_confirmed_store_page(world):  # noqa: F811
    from taiko_bot.makina import visits
    w = _prepare(world)
    stamp = w.now
    original = w.fx.provider.native_binding(ONE)

    def request():
        return _ask(w, ONE, 'makina 商店', 'retained')

    assert _lost_ack(request).card
    pending = _queue(w)
    assert len(pending) == 1
    _visibility(ONE, 1)
    assert original.observation != w.fx.provider.native_binding(ONE).observation
    w.now += visits.LEASE + 1
    with _worker():
        assert request() is None
        assert _queue(w) == pending
        assert not sql(w, "SELECT 1 FROM makina_visit WHERE page='商店'")
        _visibility(ONE, 0)
        restored = w.fx.provider.native_binding(ONE)
        assert (original.player_id, original.source, original.observation) == (
            restored.player_id, restored.source, restored.observation)
        assert original.revision != restored.revision  # Only the old keyboard must expire.
        assert request() is None
    assert sql(w, "SELECT delivered_at FROM makina_visit WHERE page='商店'") == [(stamp,)]
    assert not _queue(w) and not sql(w, 'SELECT 1 FROM makina_send_intent')
    assert not w.path.exists()


def test_already_confirmed_preview_in_recovery_can_be_selected_but_only_by_its_binding(world):
    w = _prepare(world)
    preview = _lost_ack(lambda: _ask(w, ONE, 'makina 分享 回忆 1', 'preview'))
    pending = _queue(w)
    assert preview.card and pending and not sql(w, "SELECT 1 FROM makina_visit WHERE page='分享'")
    with _worker():
        assert not _ask(w, QQ, 'makina 确认分享', 'other').card
        assert _queue(w) == pending
        confirmed = _ask(w, ONE, 'makina 确认分享', 'original')
    assert confirmed.card and confirmed.screen.feature.card == preview.screen.feature.card
    assert not _queue(w)
    assert sql(w, "SELECT page FROM makina_visit WHERE subject='shared'") == [('确认分享',)]
    assert sql(w, "SELECT count(*) FROM makina_visit WHERE page='分享'") == [(1,)]


def test_private_preview_and_first_confirmed_date_survive_later_ack_on_another_platform(world):  # noqa: F811
    w = _prepare(world)
    rewards = sql(w, 'SELECT * FROM reward ORDER BY id')
    preview = _ask(w, ONE, 'makina 分享 回忆 1', 'preview')
    assert preview.card and preview.player == ''
    first = w.now
    # A second valid binding has a private conversation of its own.
    button = dict(preview.controls)['确认分享']
    denied = _ask(w, QQ, button, 'same-command')
    assert not denied.card and '没有等待确认' in denied.text
    card = _lost_ack(lambda: _ask(w, ONE, button, 'same-command'))
    assert card.screen.feature.card == preview.screen.feature.card
    assert not sql(w, "SELECT 1 FROM growth_memory WHERE kind='share'")
    pending = _queue(w)
    assert len(pending) == 1 and not any(value in pending[0][0] for value in (ONE, QQ, '合成曲'))

    w.now += 120
    with _worker():
        second = _ask(w, QQ, 'makina 分享 回忆 1', 'preview')
        assert second.card and not second.player
        sent = _ask(w, QQ, dict(second.controls)['确认分享'], 'second')
        assert sent.card and sent.screen.feature.card == second.screen.feature.card
        assert _queue(w) == pending
        assert sql(w, "SELECT occurred_at FROM growth_memory WHERE kind='share'") == [(w.now,)]
        _ask(w, QQ, 'makina 取消分享', 'cancel')
        assert not sql(w, "SELECT 1 FROM makina_setting WHERE name='share'")
        assert _ask(w, ONE, button, 'same-command') is None
    assert not _queue(w)
    assert sql(w, "SELECT delivered_at FROM makina_visit WHERE subject='shared' ORDER BY delivered_at") == [
        (first,), (first + 120,)]
    assert sql(w, "SELECT occurred_at FROM growth_memory WHERE kind='share'") == [(first,)]
    assert not sql(w, 'SELECT 1 FROM makina_send_intent')
    assert sql(w, 'SELECT * FROM reward ORDER BY id') == rewards
    assert not w.path.exists()


def test_actual_removal_after_authorized_action_before_ack_blocks_old_replay(world):  # noqa: F811
    from taiko_bot.makina.native import NativeReadError
    w = _prepare(world)
    original = w.fx.provider.native_binding(ONE)
    earnings = sql(w, 'SELECT * FROM reward ORDER BY id')

    def remove(_reply):
        bind(w, ONE, 'remove')

    with pytest.raises(NativeReadError):
        _ask(w, ONE, 'makina 收藏回忆 1', 'chosen', accepted=remove)
    assert not _queue(w)
    assert not sql(w, "SELECT 1 FROM makina_visit WHERE page='收藏回忆'")
    assert sql(w, 'SELECT favorite_at FROM personal_memory WHERE number=1') == [(w.now,)]
    _ask(w, QQ, 'makina 取消收藏 1', 'unfavorite')
    assert sql(w, 'SELECT favorite_at FROM personal_memory WHERE number=1') == [(None,)]
    bind(w, ONE)
    assert original.observation != w.fx.provider.native_binding(ONE).observation
    with _worker():
        assert _ask(w, ONE, 'makina 收藏回忆 1', 'chosen') is None
        assert sql(w, 'SELECT favorite_at FROM personal_memory WHERE number=1') == [(None,)]
        assert '放进收藏' in _ask(w, ONE, 'makina 收藏回忆 1', 'again').text
    assert sql(w, 'SELECT * FROM reward ORDER BY id') == earnings
    assert not w.path.exists()


def test_durable_ack_survives_ordinary_intent_expiry_on_a_second_platform(world):  # noqa: F811
    from taiko_bot.makina import visits
    w = _prepare(world)
    original = w.now
    assert _lost_ack(lambda: _ask(w, ONE, 'makina 习惯提示 关', 'late')).text
    pending = _queue(w)
    assert len(pending) == 1
    w.now += visits.KEEP_INTENT + 1
    # This fresh action takes the ordinary maintenance path on the same player.
    assert '习惯提示已打开' in _ask(w, QQ, 'makina 习惯提示 开', 'restore').text
    assert _queue(w) == pending
    _visibility(ONE, 1)
    with _worker():
        assert _ask(w, ONE, 'makina 习惯提示 关', 'late') is None
        assert _queue(w) == pending
        assert "习惯提示已打开" in _ask(w, ONE, 'makina 习惯提示', 'verify').text
        _visibility(ONE, 0)
        assert _ask(w, ONE, 'makina 习惯提示 关', 'late') is None
    assert sql(w, "SELECT COUNT(*) FROM makina_visit WHERE delivered_at=? AND page='习惯提示'", original) == [(1,)]
    assert not _queue(w) and not sql(w, 'SELECT 1 FROM makina_send_intent')
    assert '习惯提示已打开' in _ask(w, ONE, 'makina 习惯提示', 'read').text
    assert not w.path.exists()


def test_stale_keyboard_and_delivered_list_use_their_original_context(world):  # noqa: F811
    w = _prepare(world)
    command = 'makina 清空清单'
    added = _ask(w, ONE, 'makina 自主练习', 'songs')
    button = dict(added.controls)['加入第 1 首']
    assert '加好了' in _ask(w, ONE, button, 'pick').text
    from legacy_buttons import old_actions
    first = old_actions(w, _ask(w, ONE, command, 'first'), actor=ONE,
                        event=SimpleNamespace(group_id='lab'))['确认清空']
    for key, actor in (('wrong', QQ), ('list', ONE)):
        if actor == ONE:
            publish(w, 4, score=910000)
            _ask(w, ONE, 'makina 结算', 'change')
            next_song = dict(_ask(w, ONE, 'makina 自主练习', 'more').controls)['加入第 1 首']
            assert '加好了' in _ask(w, ONE, next_song, 'second').text
        items = sql(w, 'SELECT chart FROM practice_checklist ORDER BY chart')
        assert len(items) == (2 if actor == ONE else 1)
        stale = _ask(w, actor, first, key)
        assert '失效' in stale.text and not stale.card and not stale.player
        with _worker():
            assert _ask(w, actor, first, key) is None
            assert sql(w, 'SELECT chart FROM practice_checklist ORDER BY chart') == items
    current = dict(_ask(w, ONE, command, 'fresh').controls)['确认清空']
    assert current != first
    _ask(w, ONE, current, 'clear')
    assert not sql(w, 'SELECT 1 FROM practice_checklist')
