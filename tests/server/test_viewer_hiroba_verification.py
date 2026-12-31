from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from da2 import hiroba_verification as verify
from da2.bot_proxy import Denied

actor = dict(userId=42, session="a"*64, tokenId=None)
request = dict(taikoId="000100200300", verificationId=19)


def profile(**updates):
    return SimpleNamespace(**dict(dict(taiko_no=request["taikoId"], nickname="あいうえお", title="太鼓"), **updates))


@pytest.mark.parametrize("bad_actor,bad_body", [
    (dict(tokenId=2), {}), (dict(session=""), {}), (dict(userId=0), {}),
    ({}, dict(taikoId="1")), ({}, dict(taikoId=123456789012)), ({}, dict(verificationId=True)),
    ({}, dict(nickname="あいうえお")), ({}, dict(title="太鼓"))
])
def test_invalid_parameters_never_reach_upstream(monkeypatch, bad_actor, bad_body):
    check, lookup = Mock(), Mock()
    monkeypatch.setattr(verify, "_check", check)
    monkeypatch.setattr(verify, "_public_profile", lookup)
    with pytest.raises(Denied):
        verify.verify({**actor, **bad_actor}, {**request, **bad_body})
    check.assert_not_called()
    lookup.assert_not_called()


def test_only_exact_card_with_live_proof_before_and_after_lookup(monkeypatch):
    lookup, check = Mock(return_value=profile()), Mock(side_effect=[False, True, False, True, True])
    monkeypatch.setattr(verify, "_public_profile", lookup)
    monkeypatch.setattr(verify, "_check", check)
    with pytest.raises(Denied):
        verify.verify(actor, request)
    lookup.assert_not_called()
    with pytest.raises(Denied) as err:
        verify.verify(actor, request)
    assert err.value.message == "hiroba-name-mismatch"
    assert verify.verify(actor, request) == dict(title="太鼓", titleplateId=0)
    check.assert_called_with(actor, request["taikoId"], 19, "あいうえお", "太鼓")
    assert lookup.call_count == 2


def test_wrong_card_or_upstream_failure_cannot_attest(monkeypatch):
    lookup = Mock(side_effect=[profile(taiko_no="000100200301"), RuntimeError("sensitive response")])
    check = Mock(return_value=True)
    monkeypatch.setattr(verify, "_public_profile", lookup)
    monkeypatch.setattr(verify, "_check", check)
    for code in ("hiroba-wrong-card", "hiroba-unavailable"):
        with pytest.raises(Denied) as err:
            verify.verify(actor, request)
        assert err.value.message == code
    assert all(len(call.args) == 3 for call in check.call_args_list)


@pytest.fixture
def public_login(monkeypatch):
    from taiko_bot.runtime.player.center.hiroba import service

    for attr, initial in (("_client", None), ("_expires", 0), ("_retry_after", 0)):
        monkeypatch.setattr(verify, attr, initial)
    login = Mock()
    monkeypatch.setattr(service, "login_hiroba_service_client", login)
    return login


def test_service_profile_retains_opaque_card_and_reuses_reader(public_login, monkeypatch):
    check = Mock(return_value=True)
    monkeypatch.setattr(verify, "_check", check)
    fetch = public_login.return_value.fetch_public_profile
    fetch.return_value = (
        '<div id="mydon_area"><div>太鼓</div><div><div>あいうえお</div></div>'
        '<div class="detail"><p>太鼓番：000100200300</p></div></div>'
    )
    for _ in range(2):
        assert verify.verify(actor, request) == dict(title="太鼓", titleplateId=0)
        check.assert_called_with(actor, "000100200300", 19, "あいうえお", "太鼓")
    public_login.assert_called_once_with(timeout=15)
    assert fetch.call_count == 2
    fetch.assert_called_with("000100200300")


def test_private_and_expired_profile_never_attest(public_login, monkeypatch):
    from taiko_bot.runtime.player.center.hiroba.client import HirobaProfilePrivateError, HirobaSessionExpiredError

    check = Mock(return_value=True)
    monkeypatch.setattr(verify, "_check", check)
    fetch = public_login.return_value.fetch_public_profile
    fetch.side_effect = [HirobaProfilePrivateError("private"), HirobaSessionExpiredError("expired")]
    for reason in ("hiroba-private", "hiroba-unavailable"):
        with pytest.raises(Denied) as err:
            verify.verify(actor, request)
        assert err.value.message == reason
    assert verify._client is None
    assert all(len(call.args) == 3 for call in check.call_args_list)


def test_login_failure_throttled_and_sanitized(public_login, monkeypatch):
    monkeypatch.setattr(verify, "_check", Mock(return_value=True))
    public_login.side_effect = RuntimeError("sensitive upstream response")
    for _ in range(2):
        with pytest.raises(Denied) as err:
            verify.verify(actor, request)
        assert err.value.message == "hiroba-unavailable"
        assert "sensitive" not in str(err.value)
    public_login.assert_called_once()
