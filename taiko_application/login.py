import base64
import json
import os
import re
import tempfile
import threading
from pathlib import Path
from typing import Any


_CONFIG_WRITE_LOCK = threading.Lock()


class TaikoLoginError(ValueError):
    pass


def _decode_jwt_part(value: str) -> dict[str, Any]:
    try:
        padding = "=" * (-len(value) % 4)
        decoded = base64.urlsafe_b64decode((value + padding).encode("ascii"))
        data = json.loads(decoded.decode("utf-8"))
    except (ValueError, UnicodeError, json.JSONDecodeError) as exc:
        raise TaikoLoginError("token 不是有效的 JWT") from exc
    if not isinstance(data, dict):
        raise TaikoLoginError("token 不是有效的 JWT")
    return data


def validate_taiko_token(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise TaikoLoginError("缺少 token")

    token = value.strip()
    if len(token) > 8192:
        raise TaikoLoginError("token 长度异常")

    parts = token.split(".")
    if len(parts) != 3 or not all(re.fullmatch(r"[A-Za-z0-9_-]+", part) for part in parts):
        raise TaikoLoginError("token 不是有效的 JWT")

    header = _decode_jwt_part(parts[0])
    payload = _decode_jwt_part(parts[1])
    if header.get("alg") != "HS256" or header.get("typ") != "JWT":
        raise TaikoLoginError("token JWT 头无效")
    if not isinstance(payload.get("id"), int) or payload["id"] <= 0:
        raise TaikoLoginError("token 缺少有效用户 id")
    if not isinstance(payload.get("exp"), int) or payload["exp"] <= 0:
        raise TaikoLoginError("token 缺少有效过期时间")
    return token


def update_taiko_config(token: str, config_path: Path) -> None:
    config_path = Path(config_path)
    with _CONFIG_WRITE_LOCK:
        with config_path.open("r", encoding="utf-8") as handle:
            config = json.load(handle)
        if not isinstance(config, dict):
            raise TaikoLoginError("太鼓 config.json 顶层必须是对象")

        config["cookie"] = token
        fd, temp_name = tempfile.mkstemp(
            prefix=f".{config_path.name}.", suffix=".tmp", dir=config_path.parent
        )
        try:
            os.fchmod(fd, config_path.stat().st_mode)
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(config, handle, ensure_ascii=False, indent=4)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp_name, config_path)
        except Exception:
            try:
                os.close(fd)
            except OSError:
                pass
            try:
                os.unlink(temp_name)
            except FileNotFoundError:
                pass
            raise


def create_login_blueprint(*, config_path: Path, authorize):
    """Mount only in an explicitly authorized center host; never enabled by import.

    The host supplies its existing authorization check. A JWT's shape is NOT
    proof that the HTTP caller is entitled to change the acquisition credential.
    """
    if not callable(authorize):
        raise TypeError("an explicit host authorization callback is required")
    from flask import Blueprint, request
    blueprint = Blueprint("taiko_login", __name__)

    @blueprint.post("/uploadTaikoLogin")
    def upload_taiko_login():
        if authorize(request) is not True:
            return {"code": 403, "msg": "无权执行此操作"}, 403
        if request.content_length is not None and request.content_length > 16 * 1024:
            return {"code": 413, "msg": "请求体过大"}, 413
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return {"code": 400, "msg": "请求体必须是 JSON 对象"}, 400
        try:
            token = validate_taiko_token(payload.get("token"))
            update_taiko_config(token, config_path)
        except TaikoLoginError as error:
            return {"code": 400, "msg": str(error)}, 400
        except (OSError, json.JSONDecodeError):
            return {"code": 500, "msg": "更新太鼓配置失败"}, 500
        return {"code": 200, "msg": "太鼓登录 token 已更新"}

    return blueprint
