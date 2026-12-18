import os
from pathlib import Path
from typing import Any, Dict

import httpx


class ManualAccountApiError(RuntimeError):
    pass


def _base_url() -> str:
    return os.getenv("TAIKO_VIEWER_INTERNAL_BASE_URL", "http://127.0.0.1:3100").rstrip("/")


def _service_token() -> str:
    if "TAIKO_DA2_RUN_ID" in os.environ:
        try:
            token = (Path(os.environ["CREDENTIALS_DIRECTORY"]) / "taiko-service-token").read_text().strip()
        except (OSError, KeyError):
            raise ManualAccountApiError("bot 服务令牌未配置") from None
    else:
        token = os.getenv("TAIKO_BOT_SERVICE_TOKEN", "").strip()
    if not token:
        raise ManualAccountApiError("bot 服务令牌未配置")
    return token


async def call_manual_account_api(
    identity_key: str, action: str, **payload: Any
) -> Dict[str, Any]:
    body = {"identityKey": str(identity_key or "").strip(), "action": action, **payload}
    return await call_bot_api("manual", body)


async def call_bot_api(endpoint: str, body: dict) -> Dict[str, Any]:
    try:
        # This endpoint is always the local center service. Ignoring inherited
        # proxy variables avoids sending credentials to a proxy and prevents a
        # broken desktop proxy from taking the bot-center link offline.
        async with httpx.AsyncClient(timeout=30.0, trust_env=False) as client:
            response = await client.post(
                f"{_base_url()}/api/taiko/internal/{endpoint}",
                headers={"X-Taiko-Bot-Token": _service_token()},
                json=body,
            )
    except httpx.HTTPError as exc:
        raise ManualAccountApiError(f"中心服务暂时不可用：{exc}") from exc
    if response.is_success:
        data = response.json()
        if not isinstance(data, dict) or data.get("ok") is False:
            raise ManualAccountApiError("中心服务响应格式错误")
        return data
    try:
        error = response.json()
    except ValueError:
        error = {}
    message = str(
        error.get("statusMessage")
        or error.get("message")
        or error.get("data", {}).get("statusMessage")
        or ""
    ).strip()
    raise ManualAccountApiError(message or f"中心服务返回 HTTP {response.status_code}")
