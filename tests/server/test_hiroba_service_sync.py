from __future__ import annotations

import pytest

from taiko_bot.runtime.player.center.hiroba.client import HirobaError, HirobaProfilePrivateError
from taiko_bot.runtime.player.center.hiroba.parser import HirobaProfile
from taiko_bot.runtime.player.center.hiroba.sync import (
    sync_bound_hiroba_userdata,
    sync_public_hiroba_userdata,
)


def test_sync_bound_hiroba_userdata_prefers_credentials_when_available(monkeypatch):
    calls: list[tuple[str, str]] = []

    def fake_public_sync(taiko_no: str, **_kwargs):
        calls.append(("public", taiko_no))
        return taiko_no

    def fake_private_sync(*_args, **kwargs):
        calls.append(("private", str(kwargs["taiko_no"])))
        return str(kwargs["taiko_no"])

    monkeypatch.setattr(
        "taiko_bot.runtime.player.center.hiroba.sync.sync_public_hiroba_userdata",
        fake_public_sync,
    )
    monkeypatch.setattr(
        "taiko_bot.runtime.player.center.hiroba.sync.sync_hiroba_userdata",
        fake_private_sync,
    )

    result = sync_bound_hiroba_userdata("123456789012", email="user@example.com", password="secret")

    assert result == "123456789012"
    assert calls == [("private", "123456789012")]


def test_sync_bound_hiroba_userdata_raises_private_profile_without_credentials(
    monkeypatch,
):
    def fake_public_sync(_taiko_no: str, **_kwargs):
        raise HirobaProfilePrivateError("private")

    monkeypatch.setattr(
        "taiko_bot.runtime.player.center.hiroba.sync.sync_public_hiroba_userdata",
        fake_public_sync,
    )

    with pytest.raises(HirobaError) as excinfo:
        sync_bound_hiroba_userdata("123456789012")

    assert "非公开资料" in str(excinfo.value)
    assert "绑定hiroba 邮箱 密码 123456789012" in str(excinfo.value)


def test_sync_public_hiroba_userdata_releases_cooldown_on_failure(monkeypatch):
    released: list[str] = []

    class _FakeClient:
        timeout = 30
        token = "service-token"

        def fetch_public_profile(self, _taiko_no: str) -> str:
            return "<html></html>"

        def fetch_public_score_list(self, _taiko_no: str, _genre: int) -> str:
            raise RuntimeError("boom")

    monkeypatch.setattr(
        "taiko_bot.runtime.player.center.hiroba.sync.peek_hiroba_sync_cooldown",
        lambda _taiko_no: None,
    )
    monkeypatch.setattr(
        "taiko_bot.runtime.player.center.hiroba.sync.acquire_hiroba_sync_slot",
        lambda _taiko_no: None,
    )
    monkeypatch.setattr(
        "taiko_bot.runtime.player.center.hiroba.sync.release_hiroba_sync_slot",
        lambda taiko_no: released.append(str(taiko_no)),
    )
    monkeypatch.setattr(
        "taiko_bot.runtime.player.center.hiroba.sync.login_hiroba_service_client",
        lambda timeout=30: _FakeClient(),
    )
    monkeypatch.setattr(
        "taiko_bot.runtime.player.center.hiroba.sync.parse_profile",
        lambda _html: HirobaProfile(
            taiko_no="123456789012",
            nickname="tester",
            title="title",
            region="JP",
        ),
    )
    monkeypatch.setattr(
        "taiko_bot.runtime.player.center.hiroba.sync.parse_mypage_achievement",
        lambda _html: {},
    )

    with pytest.raises(HirobaError, match="部分成绩读取失败"):
        sync_public_hiroba_userdata("123456789012")

    assert released == ["123456789012"]


def test_personal_otp_uses_independent_public_session(monkeypatch):
    from taiko_bot.runtime.player.center.hiroba import client, sync

    calls = []

    def challenge(*args, **kwargs):
        calls.append("personal")
        # The interactive URL must not be fetched or exposed.
        client._resolve_oauth_start_url(None, "https://example.invalid/loginOtp.html?code=private")

    def public(card, **kwargs):
        calls.append("public")
        assert not {"email", "password", "token"} & kwargs.keys()
        assert kwargs["publish"] is publisher
        return card

    publisher = object()
    monkeypatch.setattr(sync, "sync_hiroba_userdata", challenge)
    monkeypatch.setattr(sync, "sync_public_hiroba_userdata", public)
    assert sync_bound_hiroba_userdata(
        "123456789012", email="qa@example.invalid", password="qa", publish=publisher,
        on_otp=lambda: calls.append("otp"),
    ) == "123456789012"
    assert calls == ["personal", "otp", "public"]


def test_unrelated_login_failure_does_not_switch_accounts(monkeypatch):
    from taiko_bot.runtime.player.center.hiroba import sync

    def rejected(*args, **kwargs):
        raise HirobaError("login rejected")

    monkeypatch.setattr(sync, "sync_hiroba_userdata", rejected)
    monkeypatch.setattr(sync, "sync_public_hiroba_userdata", lambda *a, **k: pytest.fail("wrong route"))
    with pytest.raises(HirobaError, match="login rejected"):
        sync_bound_hiroba_userdata("123456789012", email="qa@example.invalid", password="qa")


def test_public_profile_mismatch_never_reserves_or_writes(monkeypatch):
    from types import SimpleNamespace
    from taiko_bot.runtime.player.center.hiroba import sync

    monkeypatch.setattr(sync, "peek_hiroba_sync_cooldown", lambda card: None)
    monkeypatch.setattr(sync, "login_hiroba_service_client", lambda timeout: SimpleNamespace(
        fetch_public_profile=lambda card: "profile"))
    monkeypatch.setattr(sync, "parse_profile", lambda _: HirobaProfile(taiko_no="123456789011"))
    monkeypatch.setattr(sync, "acquire_hiroba_sync_slot", lambda card: pytest.fail("wrong card"))
    with pytest.raises(HirobaError, match="does not match"):
        sync_public_hiroba_userdata("123456789012", publish=lambda *a, **k: pytest.fail("wrong card"))


def test_invalid_detail_and_wrong_chart_are_retried(monkeypatch):
    from taiko_bot.runtime.player.center.hiroba import sync
    from types import SimpleNamespace

    monkeypatch.setattr(sync.time, "sleep", lambda _: None)
    status = '<div class="scoreDetailStatus"><img class="crown" src="crown_large_2_640.png"></div>'
    pages = iter([status, status + '<div class="high_score">--</div>',
                  status + '<div class="high_score">0点</div>'])
    client = SimpleNamespace(fetch_score_detail=lambda *args: next(pages))
    fetch = lambda: sync._fetch_score_detail_with_retry(
        lambda reset: client, ("10", 5), started_at=None, request_delay=0)
    assert fetch()[0].score == 0
    client.fetch_score_detail = lambda *args: status + '<div class="high_score">0点</div>'
    monkeypatch.setattr(sync, "parse_score_detail", lambda *args: sync.HirobaScoreDetail("10", 4))
    with pytest.raises(sync.IncompleteScores):
        fetch()


def test_incomplete_genre_cannot_look_like_unplayed_catalogue():
    from taiko_bot.runtime.player.center.hiroba.completeness import checked_list, IncompleteScores
    from test_hiroba_parser_crowns import SCORE_LIST_HTML

    for page in ("<html></html>", "非公開のため閲覧できません" + SCORE_LIST_HTML,
                 SCORE_LIST_HTML.replace("song_no=100&level=4", "level=4"),
                 SCORE_LIST_HTML.replace("genre=6", "genre=7")):
        with pytest.raises(IncompleteScores):
            checked_list(page, 6)


def test_detail_redirect_cannot_supply_another_chart():
    from types import SimpleNamespace
    from taiko_bot.runtime.player.center.hiroba.client import _check_score_response

    response = SimpleNamespace(url="https://example.invalid/score_detail.php?song_no=12&level=4")
    _check_score_response(response, "score_detail.php", {"song_no": "12", "level": 4})
    with pytest.raises(HirobaError):
        _check_score_response(response, "score_detail.php", {"song_no": "12", "level": 5})


@pytest.mark.parametrize("started", [None, "2026-12-16T15:00:00+08:00"])
@pytest.mark.parametrize("sections_first", [False, True])
def test_hiroba_section_records_do_not_replace_the_chart_total(started, sections_first):
    from types import SimpleNamespace
    from taiko_bot.runtime.player.center.hiroba import sync

    status = '<div class="scoreDetailStatus"><img class="crown" src="crown_large_1_640.png"></div>'
    total = ('<div class="scoreDetailTable"><div class="high_score">912340点</div>'
             '<div class="good_cnt">567</div></div>')
    section = ('<div class="section_lavel">区間</div><div class="section_crown"></div>'
               '<div class="high_score">123450点</div><div class="good_cnt">123</div>')
    sections = '<div class="scoreDetailTable">' + section * 5 + '</div>'

    def fetch(main, end="</html>"):
        body = sections + main if sections_first else main + sections
        page = '<html><div class="scoreDetail">' + status + body + '</div>' + end
        client = SimpleNamespace(fetch_score_detail=lambda *args: page)
        return sync._fetch_score_detail_with_retry(
            lambda reset: client, ("10", 4), started_at=started, request_delay=0, max_attempts=1)

    detail, observed = fetch(total)
    assert (detail.score, detail.good) == (912340, 567)
    if started:
        assert "high_score" in observed["required_counters"]
    for invalid in ("", total * 2, total.replace("912340", "--")):
        with pytest.raises(sync.IncompleteScores):
            fetch(invalid)
    with pytest.raises(sync.IncompleteScores):
        fetch(total, end="")
