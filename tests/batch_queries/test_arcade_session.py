import asyncio
import json

import httpx
import pytest

from taiko_bot.runtime.player.center import arcade_session as session


def _exercise(*, scope="profile email", consent=None, login=None, home=None):
    def respond(request):
        url = request.url
        if url.path == "/oauth/redirect":
            authorize = httpx.URL(f"{session.ACCOUNTS}/oauth/authorize", params={
                "scope": scope, "client_id": session.MAP_CLIENT_ID,
                "redirect_uri": f"{session.MAP}/oauth/callback",
            })
            return httpx.Response(302, headers={"Location": str(authorize)})
        if url.path == "/oauth/authorize":
            return httpx.Response(302, headers={"Location": "/login?authRequestID=abc"})
        if url.path == "/login":
            return httpx.Response(200)
        if url.path == "/api/auth/login":
            assert url.host == "accounts.bemanicn.com" and request.method == "POST"
            assert json.loads(request.content) == {"login": "test", "password": "fixture"}
            return httpx.Response(200, json={"code": 0, "data": login or {"mfa_required": False}})
        if url.path == "/api/oauth/consent":
            assert request.method == "GET" and url.params["authRequestID"] == "abc"
            data = consent or {"redirect": f"{session.ACCOUNTS}/oauth/authorize/callback?id=abc"}
            return httpx.Response(200, json={"code": 0, "data": data})
        if url.path == "/oauth/authorize/callback":
            return httpx.Response(302, headers={"Location": f"{session.MAP}/oauth/callback"})
        if url.path == "/oauth/callback":
            page = {"props": {"auth": {"user": {"id": 1}}}, "version": "release-1"}
            return httpx.Response(200, text=home or (
                '<script data-page="app" type="application/json">' + json.dumps(page) + '</script>'
            ))
        raise AssertionError(url.path)

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond), follow_redirects=True) as client:
            await session.open_map_session(client, "test", "fixture")
            assert client.headers["X-Inertia"] == "true"
            assert client.headers["X-Inertia-Version"] == "release-1"

    asyncio.run(run())


def test_map_session_reuses_existing_grant_and_dynamic_version():
    _exercise()


@pytest.mark.parametrize("options, reason", [
    ({"scope": "profile email extra"}, "授权信息"),
    ({"login": {"mfa_required": True}}, "二次验证"),
    ({"consent": {"scopes": ["email"]}}, "重新授权"),
    ({"consent": {"redirect": "https://example.invalid/"}}, "重新授权"),
    ({"home": "<html>login</html>"}, "页面格式"),
])
def test_map_session_stops_on_unexpected_authorization(options, reason):
    with pytest.raises(RuntimeError, match=reason):
        _exercise(**options)
