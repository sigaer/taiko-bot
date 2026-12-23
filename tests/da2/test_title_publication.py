from contextlib import nullcontext

from da2 import catalog_daily as daily, catalog_store, runtime, wahlap
from da2.ops import official_titles as service
from da2.slim import catalog
from maintenance.da2.production import catalog_refresh


def test_expired_login_skips_network_and_rebuilds_only_links(monkeypatch, capsys):
    monkeypatch.setattr(runtime, "session", lambda *a, **kw: nullcontext(None))
    def expired(cur):
        raise wahlap.UpstreamError("private")
    monkeypatch.setattr(wahlap, "active_login", expired)
    assert catalog_refresh.fetch_official() == {}
    log = capsys.readouterr().err
    assert "expired" in log and "private" not in log
    old = {daily.TITLES: {"titles": [{"uid": 42}]}, service.WIKI: {}}
    documents = {daily.SONGS: [{"id": 123}]}
    monkeypatch.setattr(daily, "title_relations", lambda titles, songs, wiki: {"link": (titles["titles"][0]["uid"],songs[0]["id"])})
    daily.update_title_documents(old, {}, documents)
    assert documents[service.RELATIONS] == {"link": (42,123)}
    assert daily.TITLES not in documents


def test_refresh_rebuilds_unchanged_catalog_once_and_ignores_timestamp(monkeypatch):
    before = {"titles": [{"uid": 1}]}
    cached = {service.WIKI: {}, service.RELATIONS: {"generated_at": "old", "songs": [1]}}
    monkeypatch.setattr(catalog_store, "read_shared_documents", lambda *a: cached)
    monkeypatch.setattr(catalog, "catalogue_rows", lambda cur: ([1], []))
    monkeypatch.setattr(daily, "title_relations", lambda titles, songs, wiki: {
        "generated_at": "new", "songs": [titles["titles"][0]["uid"]]})
    assert service.title_documents(None, before, before["titles"], rebuild=True) == {}
    cached[service.RELATIONS]["songs"] = []
    assert service.title_documents(None, before, before["titles"], rebuild=False) == {}
    assert set(service.title_documents(None, before, before["titles"], rebuild=True)) == {service.RELATIONS}
    changed = service.title_documents(None, before, [{"uid": 2}], rebuild=False)
    assert changed[service.NAME]["titles"] == [{"uid": 2}]
    assert changed[service.RELATIONS]["songs"] == [2]


def test_hidden_links_require_complete_ids_and_event_is_query_only(tmp_path, monkeypatch):
    from taiko_bot.runtime.player.center import song_title_showcase as show
    from taiko_bot.runtime.player.center import published_title_links as links
    path = tmp_path / "titles.json"
    path.touch()
    row = dict(reviewed_hidden=True, title_name="event", title_ids=[3], song_ids=[5], song_match="matched")
    binding = dict(official_title_id=3, title_name="event", song_ids=[5], complete=True)
    document = dict(schema_version=2, title_bindings=[binding], relations=[row,dict(row,title_ids=[2])])
    monkeypatch.setattr(links, "load_public_json", lambda path: document)
    assert links.reviewed_links(path) == (row,)
    assert not show._record_satisfies({"clear_cnt":9,"full_combo_cnt":3}, "event_play")


def test_expired_worker_retries_without_page_visit(monkeypatch):
    import pytest
    from taiko_bot.services import title_catalog

    attempts = []
    def refresh(fetch, *, rebuild):
        attempts.append(rebuild)
        if len(attempts) == 1:
            raise wahlap.UpstreamError("expired")
        return "published", 1

    class End(Exception):
        pass

    def select(readers, *_):
        if len(attempts) == 2:
            raise End
        return (readers if not attempts else [], [], [])

    from unittest.mock import MagicMock
    monkeypatch.setenv("LISTEN_PID", str(service.os.getpid()))
    monkeypatch.setenv("LISTEN_FDS", "1")
    monkeypatch.setattr(service, "refresh", refresh)
    monkeypatch.setattr(service.socket, "socket", MagicMock())
    monkeypatch.setattr(service.select, "select", select)
    monkeypatch.setattr(service, "time", type("Clock", (), {"monotonic": lambda: len(attempts)*title_catalog.TITLE_REFRESH_SECONDS}))
    monkeypatch.setattr(service.sys, "path", service.sys.path.copy())
    with pytest.raises(End):
        service.serve()
    assert attempts == [True,True]


def test_notification_never_sends_login_data_or_fails_a_renewal(monkeypatch):
    from unittest.mock import MagicMock
    from da2.ops import renew
    monkeypatch.setenv("TAIKO_DA2_MODE", "production")
    factory = MagicMock()
    monkeypatch.setattr(renew.socket, "socket", factory)
    conn = factory.return_value.__enter__.return_value
    conn.connect.side_effect = OSError()
    renew._notify_titles()
    conn.connect.assert_called_once_with("/run/taiko-da2-titles.sock")
    conn.sendall.assert_not_called()
