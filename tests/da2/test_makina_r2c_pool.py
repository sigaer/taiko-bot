"""Only the long-lived message process should reserve nested score leases."""
from contextlib import contextmanager
from unittest.mock import Mock

import pytest

from da2.ops import access, production, resident


@pytest.mark.parametrize('service,mode,retained', [
    ('bot', 'live', 3), ('bot', 'offline', 1), ('sync', 'live', 1),
    ('worker', '', 1), ('timer', '', 1)])
def test_live_resident_only(service, mode, retained, monkeypatch):
    checked = []
    made = Mock()
    monkeypatch.setenv('TAIKO_MESSAGE_MODE', mode)
    monkeypatch.setattr(resident, 'check_identity', lambda role: checked.append(('identity', role)))
    monkeypatch.setattr(production, 'settings', lambda: (service, 'fixture', 1, '123'))
    monkeypatch.setattr(production, '_pool', None)
    monkeypatch.setattr(production, '_identity', None)
    monkeypatch.setattr(access, 'credential', lambda role: 'synthetic')
    monkeypatch.setattr(access, 'ThreadedConnectionPool', made)

    @contextmanager
    def probe(domain):
        assert checked[0] == ('identity', service)
        checked.append(('probe', domain))
        production.pool()
        yield Mock()

    monkeypatch.setattr(resident, 'acceptance', probe)
    resident.ready(service)
    maximum, scopes = access.BUDGET[service]
    assert checked == [('identity', service), *(('probe', scope) for scope in scopes)]
    made.assert_called_once()
    assert made.call_args.args == (retained, maximum)
    assert made.call_args.kwargs['user'] == 'taiko_' + service
    assert production.pool().pool is made.return_value


def test_identity_check_precedes_pool(monkeypatch):
    monkeypatch.setenv('TAIKO_MESSAGE_MODE', 'live')
    monkeypatch.setattr(resident, 'check_identity', Mock(side_effect=ValueError('denied')))
    monkeypatch.setattr(resident, 'pool', Mock())
    with pytest.raises(ValueError, match='denied'):
        resident.ready('bot')
    resident.pool.assert_not_called()


@pytest.mark.parametrize('retain', [False, True, -1, 0, 4, 17])
def test_invalid_idle_count_is_rejected_before_open(retain, monkeypatch):
    create = Mock()
    monkeypatch.setattr(access, 'ThreadedConnectionPool', create)
    monkeypatch.setattr(access, 'credential', Mock(side_effect=AssertionError))
    with pytest.raises(ValueError, match='invalid pool'):
        access.Pool('bot', 3, retain=retain)
    create.assert_not_called()
