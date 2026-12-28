"""Real matcher, QQ request adapter, synthetic upstream pages and a fresh DA2 cluster only."""
import asyncio
import os
from pathlib import Path

import pytest
from test_growth_postgres import db, _reject_legacy  # noqa: F401
from test_makina_r2c_producer import player, hiroba_pull, wahlap_pull, rows, cn, detail  # noqa: F401

pytestmark = [pytest.mark.usefixtures('score_contracts', 'empty_score_database'), pytest.mark.skipif(
    not os.getenv('DA2_TEST_SOCKET'), reason='requires private DA2 test cluster')]


@pytest.fixture(scope='module', autouse=True)
def load_matchers():
    import nonebot
    try:
        nonebot.get_driver()
    except ValueError:
        nonebot.init(_env_file='/dev/null')
    from taiko_bot.runtime.player import entry  # noqa: F401


@pytest.mark.parametrize('source,kind', [('wahlap', 'group'), ('hiroba', 'c2c')])
def test_first_update_commits_before_one_click_settlement(request, source, kind, monkeypatch, tmp_path, db):
    from da2 import wahlap
    from taiko_bot.runtime.player.center.bot_binding_mutation import mutate_bot_binding
    from taiko_bot.runtime.player.center.tinfo_provider import TinfoHostProvider
    from taiko_bot.runtime.player.center.hiroba.cooldown import release_hiroba_sync_slot
    from test_r2c_transport_audit import _registered
    from qq_roundtrip import WireBot, event

    w, stage = request.getfixturevalue(source + '_pull')
    w.fx.root = tmp_path
    w.fx.batches = tmp_path / 'batches'
    w.path = w.engine.ledger.path
    w.fx.provider = TinfoHostProvider(connection_factory=_reject_legacy, userdata_root=w.fx.userdata)
    w.fx.actor = 'qq_official:bound'
    mutate_bot_binding(w.fx.actor, 'upsert', value=w.fx.player, source=source, connection_factory=_reject_legacy)
    if source == 'wahlap':
        monkeypatch.setattr(wahlap, 'enabled', lambda: True)
        sql = (Path(__file__).resolve().parents[2] / 'maintenance/da2/production/wahlap.sql').read_text()
        slots = sql[sql.index('CREATE TABLE IF NOT EXISTS score.wahlap_slot'):sql.index(
            'CREATE TABLE IF NOT EXISTS score.wahlap_credential')]
        with db[0] as conn, conn.cursor() as cur:
            cur.execute(slots.replace("'taiko_bot'", "'da2_admin'"))

    def respond(plays, score):
        stage([cn(4, plays, w.now - 5, score=score)] if source == 'wahlap' else
              {1: detail(plays, score)}, stage_only=True)

    def dispatch(key):
        msg = event(kind, 'makina 更新并结算', key=key)
        wire = WireBot()
        with _registered(w) as route:
            asyncio.run(route(wire, msg))
        return wire

    respond(8, 820000)
    wire = dispatch('first')
    assert len(wire.sent) == (1 if source == 'wahlap' else 2), wire.sent
    assert '本周成长' in dict(wire.keys), wire.sent
    assert rows(w, 'SELECT page FROM makina_visit') == [('更新并结算',)]
    assert not rows(w, 'SELECT id FROM practice_event')
    assert not dispatch('first').sent
    cooldown = dispatch('again')
    assert dict(cooldown.keys)['只结算已有成绩'] == 'makina 结算'
    assert len(cooldown.sent) == 1
    def release():
        if source == 'hiroba':
            release_hiroba_sync_slot(w.fx.player)
        else:
            with db[0] as conn, conn.cursor() as cur:
                cur.execute('DELETE FROM score.wahlap_slot WHERE source_id=%s', (w.fx.player,))

    release()
    w.now += 4000
    respond(9, 870000)
    # Keep the matcher inside the first network call while an independent
    # request sees the same current selection. Neither can own a score lease.
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from taiko_bot.runtime.player.center import lifecycle_host as host, update_flow
    from taiko_bot.runtime.player.center.hiroba import sync
    entered, resume = Event(), Event()
    calls = []
    module, name = ((wahlap, 'fetch_for_bot') if source == 'wahlap'
                    else (sync, 'login_hiroba_service_client'))
    original = getattr(module, name)

    def hold(*args, **kwargs):
        calls.append(1)
        entered.set()
        assert len(calls) == 1
        assert resume.wait(60)
        return original(*args, **kwargs)

    async def standalone():
        if source == 'wahlap':
            return await update_flow.update_scores(w.fx.player, w.fx.actor, host._execute_taiko_update,
                                                   reserve=host.try_acquire_taiko_update_slot)
        # Both outer peeks could have run just before the winning slot was
        # acquired. Admission inside the native path must still exclude us.
        mp.setattr(host, 'peek_hiroba_sync_cooldown', lambda card: None)
        return await update_flow.update_scores(w.fx.player, w.fx.actor, host._execute_hiroba_update,
                                               peek=host.peek_hiroba_sync_cooldown,
                                               start=lambda: asyncio.sleep(0))

    with monkeypatch.context() as mp, ThreadPoolExecutor(1) as pool:
        mp.setattr(module, name, hold)
        winner = pool.submit(dispatch, 'second')
        try:
            assert entered.wait(60)
            assert asyncio.run(standalone())['reason'] == 'cooldown'
        finally:
            resume.set()
        wire = winner.result()
        assert calls == [1]
    assert len(wire.sent) == (1 if source == 'wahlap' else 2)
    assert '本周成长' in dict(wire.keys)
    assert len(rows(w, "SELECT id FROM practice_event WHERE kind='play'")) == 1
    assert len(rows(w, "SELECT id FROM reward WHERE kind='PracticeReward'")) == 1
    assert not dispatch('second').sent

    # Partial or absent source response must leave both the score and growth
    # receipts untouched. The independent settlement remains available.
    release()
    w.now += 4000
    with w.fx.reader.grant(w.fx.actor) as grant:
        prior = grant.publication_id
    if source == 'hiroba':
        stage({1: detail(10).replace('<div class="high_score">820,000点</div>', '')}, stage_only=True)
    else:
        stage(None, stage_only=True)
    failed = dispatch('partial')
    assert dict(failed.keys)['只结算已有成绩'] == 'makina 结算'
    with w.fx.reader.grant(w.fx.actor) as grant:
        assert grant.publication_id == prior
    assert len(rows(w, "SELECT id FROM reward WHERE kind='PracticeReward'")) == 1
    assert len(rows(w, "SELECT id FROM makina_visit WHERE page='更新并结算'")) == 2
    if source == 'hiroba':
        from taiko_bot.runtime.player.center.hiroba.cooldown import peek_hiroba_sync_cooldown
        assert not peek_hiroba_sync_cooldown(w.fx.player)
