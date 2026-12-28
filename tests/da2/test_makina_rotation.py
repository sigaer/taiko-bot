"""QQ preference -> current sheet -> two-image rotation on private PostgreSQL."""
import asyncio
import os
from types import SimpleNamespace

import pytest

from test_growth_postgres import db, world, _reject_legacy  # noqa: F401
from test_makina_r2c_audit import QQ, begin, bind, sql

pytestmark = [pytest.mark.usefixtures('score_contracts', 'empty_score_database'), pytest.mark.skipif(
    not os.getenv('DA2_TEST_SOCKET'), reason='requires private DA2 test cluster')]


@pytest.mark.parametrize('kind', ['group', 'c2c'])
@pytest.mark.parametrize('recover', [False, True])
def test_rotation_acknowledges_the_new_sheet_once(world, monkeypatch, tmp_path, kind, recover):
    import nonebot
    try:
        nonebot.get_driver()
    except ValueError:
        nonebot.init(_env_file='/dev/null')
    from test_r2c_transport_audit import _registered
    from qq_roundtrip import WireBot, event, Press
    from taiko_bot.runtime.player import entry, recommendation, unified_recommendation as route, makina
    from taiko_bot.runtime.player.center.tinfo_provider import TinfoHostProvider
    from taiko_bot.portfolio.acceptance import digest
    from test_native import action

    w = begin(world)
    bind(w, QQ)
    w.fx.root, w.fx.batches = tmp_path, tmp_path / 'batches'
    w.path = w.engine.ledger.path

    def provider():
        return TinfoHostProvider(connection_factory=_reject_legacy, userdata_root=w.fx.userdata)

    monitor = SimpleNamespace(enroll=lambda _: None)
    w.fx.provider = provider()
    monkeypatch.setattr(entry, 'create_provider', provider)
    monkeypatch.setattr(recommendation, 'UNIFIED', monitor)
    monkeypatch.setattr(recommendation, 'unified_recommendation', route, raising=False)
    monkeypatch.setattr(route, 'time', lambda: w.now)
    monkeypatch.setattr(route, 'catch_up', lambda *args, **kwargs: None)
    diagnostics = []
    monkeypatch.setattr(makina, 'error_diagnostics', lambda error, code: diagnostics.append(type(error).__name__))
    monkeypatch.setattr(route, 'logger', SimpleNamespace(warning=lambda msg, *args: diagnostics.append(msg)))
    calls = []

    def query(root, player, publication, current, songs, observed, *, operation, verify, previous_families):
        assert operation == 'rotate' and previous_families
        calls.append(operation)
        pool = [dict(action(i), currentScore=820000, status='当前分数') for i in range(11, 23)]
        return w.fx.store.query(publication['commitId'], digest(current), current,
            lambda: dict(catalogRevision='qa', cohortRevision='qa', coreVersion='qa', modelVersions={},
                         scoringAssumption='', candidatePool=pool),
            operation=operation, verify=verify, sequence=publication['sequence'], previous_families=previous_families)

    monkeypatch.setattr(route, 'query', query)

    def dispatch(text, key):
        wire = WireBot()
        with _registered(w) as handler:
            asyncio.run(handler(wire, event(kind, text, key=key, actor=QQ.split(':')[1])))
        return wire

    initial = w.fx.store.held_receipt(growth=False)
    assert initial
    dispatch('makina', 'home')
    source = dispatch('makina 偏好', 'menu')
    assert '换一批' in dict(source.keys), (list(dict(source.keys)), diagnostics)
    key = dict(source.keys)['换一批']
    if recover:
        retry = dispatch(Press(str(key), 'missing-index=='), 'missing')
        assert not calls and w.fx.store.held_receipt(growth=False) == initial
        key = dict(retry.keys)['确认换批']
        assert key.reference == retry.index
    result = dispatch(key, 'confirm')
    assert not diagnostics, diagnostics
    assert calls == ['rotate']
    assert len(result.posts) == 2
    assert all(packet.get('markdown') for _, packet in result.posts)
    assert '换批与偏好' in dict(result.keys)
    after = w.fx.store.held_receipt(growth=False)
    assert after['id'] == initial['id'] + 1
    assert after['actions'] != initial['actions'] and w.fx.store.held_sheet()['displayActions']
    assert not dispatch(key, 'confirm').posts
    assert '换批与偏好' in dict(dispatch(key, 'double').keys)
    assert w.fx.store.held_receipt(growth=False) == after
    assert calls == ['rotate'] and not diagnostics
    assert not sql(w, 'SELECT id FROM reward')
