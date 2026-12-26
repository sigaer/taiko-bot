"""PostgreSQL: every fence reads the committed binding and release, never a snapshot that is still open."""
import asyncio
import os

import pytest
from test_growth_postgres import _reject_legacy, db, world  # noqa: F401 - isolated runtime fixtures

pytestmark = [pytest.mark.usefixtures('score_contracts'), pytest.mark.skipif(
    not os.getenv('DA2_TEST_SOCKET'), reason='requires private DA2 test cluster')]


def _bind(w, player):
    from taiko_bot.runtime.player.center.bot_binding_mutation import mutate_bot_binding
    mutate_bot_binding(w.fx.actor, 'upsert', value=player, source=w.fx.source, connection_factory=_reject_legacy)


def _release(conn, run, value=None):
    with conn, conn.cursor() as cur:
        cur.execute('SELECT revision FROM catalog.release WHERE run_id=%s', (run,))
        old, = cur.fetchone()
        cur.execute('UPDATE catalog.release SET revision=%s WHERE run_id=%s', (value or 'sha256:changed', run))
    return old


@pytest.mark.parametrize('kind', ('binding', 'catalog'))
def test_every_fence_of_one_request(world, db, monkeypatch, kind):  # noqa: F811
    from taiko_bot.makina.native import NativeGrant, NativeReadError
    from taiko_bot.makina.service import handle_text

    w = world()
    conn, run = db
    original = NativeGrant._verify
    count = at = serial = 0
    undo = []

    def change():
        if kind == 'binding':
            _bind(w, '20002')
            undo.append(lambda: _bind(w, w.fx.player))
        else:
            old = _release(conn, run)
            undo.append(lambda: _release(conn, run, old))

    def verify(grant, player_id):
        nonlocal count
        original(grant, player_id)
        count += 1
        if count == at:
            change()

    monkeypatch.setattr(NativeGrant, '_verify', verify)

    def rows():
        with w.engine.ledger.snapshot() as tx:
            return [tx.execute(f'SELECT count(*) FROM {table}').fetchone()[0]
                    for table in ('makina_visit', 'makina_visit_event', 'reward')]

    def send(after=0):
        nonlocal count, at, serial
        count, at, serial = 0, after, serial + 1
        sent = []

        async def receive(body, check, **_):
            check()
            sent.append(count)
        asyncio.run(handle_text(w.fx.actor, 'makina', w.fx.reader, w.engine, receive,
                                request_key=f'fence/{serial}', clock=lambda: w.now))
        return sent

    send()
    transport, = send()
    total = count
    assert 0 < transport < total
    for after in range(1, total):
        before = rows()
        with pytest.raises(NativeReadError) as error:
            send(after)
        assert error.value.code == 'changed' and count == after
        while undo:
            undo.pop()()
        if after < total - 1:
            assert rows() == before
    assert send()


def test_a_fence_ignores_an_older_open_snapshot(world, db):  # noqa: F811
    from da2.runtime import reading, session
    from taiko_bot.makina.native import NativeReadError

    w = world()
    conn, run = db
    with pytest.raises(NativeReadError, match='changed'), w.fx.reader.grant(w.fx.actor) as grant:
        with reading('catalog') as cur, reading('principal'):
            cur.execute('SELECT revision FROM catalog.release WHERE run_id=%s', (run,))
            old, = cur.fetchone()
            grant.verify()
            _release(conn, run)
            with session('catalog', readonly=True) as same:
                same.execute('SELECT revision FROM catalog.release WHERE run_id=%s', (run,))
                assert same.fetchone() == (old,)
            with session('catalog') as other:
                assert other is not cur
            grant.verify()
            pytest.fail('verified through a stale snapshot')


def test_display_keeps_issued_charts_after_cache_eviction(world, db, monkeypatch):  # noqa: F811
    from taiko_bot.makina import display_catalog, qq, service
    from taiko_bot.makina.native import NativeReadError

    w = world()
    with w.fx.reader.grant(w.fx.actor) as grant:
        release = grant.display_charts
        display_catalog._read.cache_clear()
        with monkeypatch.context() as patch:
            def no_reread(*args, **options):
                pytest.fail('opened a second catalog snapshot to draw a page')

            patch.setattr(display_catalog, 'snapshot', no_reread)
            for name in ('makina', 'makina 清单', 'makina 回信', 'makina 适用目标', 'makina 周年'):
                assert service._prepare(w.engine, grant, qq.parse(name), w.now).reply.text
                assert grant.display_charts is release
        old = _release(*db)
        try:
            with pytest.raises(NativeReadError, match='changed'):
                grant.verify()
        finally:
            _release(*db, old)
