from contextlib import nullcontext

import pytest


@pytest.mark.parametrize('member_denied', [False, True])
def test_qq_authorization_denial_is_not_an_unknown_migration(monkeypatch, member_denied):
    from da2 import proxy_bindings as proxy
    from taiko_bot.runtime.player.center import bot_qq_migration as migration

    principal = 'onebot_v11:12345678'

    def deny(*args, **kwargs):
        raise proxy.Denied()

    monkeypatch.setattr(migration, '_locked', lambda *_: nullcontext((object(), True)))
    monkeypatch.setattr(migration, '_capture', lambda *_: {principal: ([], False)})
    monkeypatch.setattr(proxy, 'authorize', (lambda *_, **kw: 'service/test') if member_denied else deny)
    monkeypatch.setattr(proxy, 'check_members', deny)
    with pytest.raises(migration.QqMigrationAuthorityError) as exc:
        proxy.qq({}, dict(action='issue', principal=principal))
    assert exc.value.status == 403


def test_live_source_job_rechecks_the_original_binding(monkeypatch):
    from hashlib import sha256
    from da2 import proxy_scores
    from taiko_bot.runtime.player.center.source_mutation import SourceAuthorityError, run_source_mutation

    actor = dict(kind="session", userId=7, credential="a" * 64)
    grant = dict(kind="owner", binding=dict(id="27", taiko_id="0012345", source="hiroba"))
    request = dict(scope="hiroba_sync", source="0012345", operationId="b" * 32, actor=actor,
                   grant=grant, includeImage=True, showAll=False, email="", password="")
    monkeypatch.setenv("TAIKO_DA2_RUN_ID", "example")
    monkeypatch.setenv("TAIKO_DA2_MODE", "production")

    def check(account, body, *, cache_root):
        assert account == dict(userId=7, session=sha256(b"a" * 64).hexdigest(), bindingId="27")
        assert body["platform"] == "hiroba" and body["operationId"] == request["operationId"]
        raise proxy_scores.Denied()

    monkeypatch.setattr(proxy_scores, "update", check)
    with pytest.raises(SourceAuthorityError) as exc:
        run_source_mutation(request, connection_factory=lambda: pytest.fail("unexpected SQL connection"),
                            userdata_root=None, cache_root="/tmp")
    assert exc.value.status == 403


def test_legacy_driver_is_never_loaded_in_a_da2_process(monkeypatch):
    import builtins
    from taiko_bot.runtime.player.center.taiko_db import get_taiko_db_connection

    original = builtins.__import__

    def check(name, *args, **kwargs):
        assert name not in ("pymysql", "aiomysql")
        return original(name, *args, **kwargs)

    monkeypatch.setenv("TAIKO_DA2_RUN_ID", "example")
    monkeypatch.setattr(builtins, "__import__", check)
    with pytest.raises(RuntimeError):
        get_taiko_db_connection()
