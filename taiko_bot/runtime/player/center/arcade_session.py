"""Use the map's own OAuth request and the account's existing authorization."""
from __future__ import annotations

import json
import re

import httpx

MAP = "https://map.bemanicn.com"
ACCOUNTS = "https://accounts.bemanicn.com"
MAP_CLIENT_ID = "94efc137-0b63-4e1b-ae7e-0cd43dc86961"


def _account_data(response: httpx.Response) -> dict:
    if response.is_success:
        try:
            payload = response.json()
        except ValueError:
            payload = None
        if isinstance(payload, dict) and payload.get("code") == 0 and isinstance(payload.get("data"), dict):
            return payload["data"]
    raise RuntimeError("BEMANICN 账号登录或授权失败。")


def _map_version(response: httpx.Response) -> str:
    # Inertia embeds its bootstrap JSON in a script. Subsequent requests need
    # this release's version, even for city queries using a cached national list.
    match = re.search(r'<script\b[^>]*\bdata-page="app"[^>]*>(.*?)</script>', response.text, re.S)
    if response.is_success and match:
        try:
            page = json.loads(match[1])
            if page["props"]["auth"]["user"] and page["version"]:
                return page["version"]
        except (ValueError, KeyError, TypeError):
            pass
    raise RuntimeError("鼓众地图登录失败或页面格式已变更。")


async def open_map_session(client: httpx.AsyncClient, email: str, password: str) -> None:
    entry = await client.get(f"{MAP}/oauth/redirect", follow_redirects=False)
    request = entry.next_request
    if request is None or request.url.copy_with(query=None) != httpx.URL(f"{ACCOUNTS}/oauth/authorize"):
        raise RuntimeError("鼓众地图授权地址异常。")
    params = request.url.params
    if (params.get("client_id") != MAP_CLIENT_ID
            or params.get("redirect_uri") != f"{MAP}/oauth/callback"
            or not set(params.get("scope", "").split()) <= {"profile", "email"}):
        raise RuntimeError("鼓众地图授权信息已变更，请联系管理员。")

    prompt = await client.send(request, follow_redirects=True)
    request_id = prompt.url.params.get("authRequestID")
    if not request_id or prompt.url.copy_with(query=None) != httpx.URL(f"{ACCOUNTS}/login"):
        raise RuntimeError("无法初始化 BEMANICN 登录会话。")
    login = await client.post(
        f"{ACCOUNTS}/api/auth/login",
        json={"login": email, "password": password},
        follow_redirects=False,
    )
    if _account_data(login).get("mfa_required"):
        raise RuntimeError("BEMANICN 账号需要二次验证，请联系管理员。")

    consent = await client.get(
        f"{ACCOUNTS}/api/oauth/consent",
        params={"authRequestID": request_id},
        follow_redirects=False,
    )
    callback = httpx.URL(f"{ACCOUNTS}/oauth/authorize/callback", params={"id": request_id})
    # Never grant new scopes from a chat command or follow an arbitrary URL.
    if _account_data(consent).get("redirect") != str(callback):
        raise RuntimeError("鼓众地图需要重新授权，请联系管理员。")
    home = await client.get(callback, follow_redirects=True)
    client.headers.update({
        "Accept": "text/html, application/xhtml+xml",
        "X-Requested-With": "XMLHttpRequest",
        "X-Inertia": "true",
        "X-Inertia-Version": _map_version(home),
    })
