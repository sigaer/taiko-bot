import httpx
import pytest
from starlette.testclient import TestClient, _TestClientTransport

from taiko_bot import local_api
from test_private_read_cache import cfg, transport


class OwnedAppClient(TestClient):
    def send(self, request, **kwargs):
        # Explicit ASGI transport only; the guarded validator forbids sockets.
        assert isinstance(self._transport, _TestClientTransport)
        return self._send_single_request(request)


@pytest.mark.parametrize("kind", ["current", "history"])
def test_actual_local_api_never_lends_configured_service_credentials_to_anonymous_callers(cfg, monkeypatch, kind):
    monkeypatch.setattr(local_api, "get_settings", lambda: cfg)
    calls = transport(monkeypatch, lambda request: httpx.Response(200, json={"songs": [], "snapshots": []}))
    app = local_api.create_app()
    path = "/v1/userdata/1001" + ("/history" if kind == "history" else "")
    with OwnedAppClient(app) as client:
        for headers in [{}, {"authorization": "Basic secret"}, {"authorization": "Bearer short"}]:
            response = client.get(path, headers=headers)
            assert response.status_code == 401
        assert not calls
        response = client.get(path, headers={"authorization": "Bearer " + "a" * 24})
        assert response.status_code == 200
        assert calls[0].headers["authorization"] == "Bearer " + "a" * 24
        assert cfg.viewer_developer_token not in calls[0].headers["authorization"]


@pytest.mark.parametrize("kind", ["current", "history"])
def test_local_api_revocation_propagates_403_instead_of_stale_cache_or_404(cfg, monkeypatch, kind):
    monkeypatch.setattr(local_api, "get_settings", lambda: cfg)
    state = {"status": 200}
    calls = transport(monkeypatch, lambda request: httpx.Response(state["status"], json={"songs": [], "snapshots": []}, headers={"etag": '"taiko-' + kind + '-v1-' + "a" * 64 + '"'}))
    app = local_api.create_app()
    path = "/v1/userdata/1001" + ("/history" if kind == "history" else "")
    with OwnedAppClient(app) as client:
        assert client.get(path, headers={"authorization": "Bearer " + "a" * 24}).status_code == 200
        state["status"] = 403
        denied = client.get(path, headers={"authorization": "Bearer " + "a" * 24})
        assert denied.status_code == 403 and len(calls) == 2


def test_offline_client_reads_only_authorized_viewer_results(cfg, monkeypatch):
    import sqlite3

    from taiko_bot import settings as client_settings
    from taiko_bot.runtime.player.client.hiroba import credentials

    def forbidden(*args, **kwargs):
        pytest.fail("legacy client state or configuration accessed")

    monkeypatch.setenv("TAIKO_DA2_RUN_ID", "e435119f-2957-4e0e-8da5-5495cc505f14")
    monkeypatch.setenv("TAIKO_BOT_ROOT", str(cfg.root_dir))
    monkeypatch.delenv("TAIKO_VIEWER_BASE_URL", raising=False)
    monkeypatch.setattr(client_settings, "load_dotenv", forbidden)
    assert not client_settings.get_settings.__wrapped__().viewer_base_url
    monkeypatch.setattr(sqlite3, "connect", forbidden)
    monkeypatch.setattr(local_api, "get_settings", lambda: cfg)
    monkeypatch.setattr(local_api, "ensure_storage_layout", forbidden)
    monkeypatch.setattr(local_api, "ensure_schema", forbidden)
    for lookup in (credentials.load_hiroba_credentials, credentials.load_hiroba_credential_owner):
        with pytest.raises(RuntimeError, match="SQLite is disabled"):
            lookup("1001")

    status = [200, 403]
    calls = transport(monkeypatch, lambda request: httpx.Response(status.pop(0), json={"songs": []}))
    headers = {"authorization": "Bearer " + "z" * 24}
    with OwnedAppClient(local_api.create_app()) as client:
        assert client.get("/v1/userdata/1001").status_code == 401
        assert client.get("/v1/userdata/1001", headers=headers).status_code == 200
        assert client.get("/v1/userdata/1001", headers=headers).status_code == 403
        assert client.put("/v1/userdata/1001", json={"payload": {}}).status_code == 410
        assert client.get("/v1/runtime/draw-guess").status_code == 503
        assert client.put("/v1/runtime/draw-guess", json={"payload": {}}).status_code == 503
    assert [call.headers["authorization"] for call in calls] == [headers["authorization"]] * 2
    for path in (cfg.sqlite_path, cfg.multi_bind_path, cfg.hiroba_cooldown_path, cfg.draw_guess_db_path):
        assert not path.exists()


def test_offline_client_startup_does_not_recreate_legacy_storage(monkeypatch):
    import asyncio
    import runpy
    from types import SimpleNamespace

    import nonebot

    monkeypatch.setenv("TAIKO_DA2_RUN_ID", "e435119f-2957-4e0e-8da5-5495cc505f14")
    register = lambda callback: callback
    driver = SimpleNamespace(on_startup=register, on_shutdown=register)
    monkeypatch.setattr(nonebot, "get_driver", lambda: driver)
    startup = runpy.run_module("taiko_runtime_init")["_prepare_runtime"]

    def forbidden(*args, **kwargs):
        pytest.fail("legacy startup storage or live synchronization invoked")

    for name in ("ensure_runtime_dirs", "ensure_schema", "ensure_storage_layout",
                 "sync_public_datasets_once", "start_background_asset_sync", "start_cleanup_task"):
        monkeypatch.setitem(startup.__globals__, name, forbidden)
    asyncio.run(startup())
