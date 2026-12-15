from __future__ import annotations

import os
from typing import Any, Dict

from .runtime_env import load_runtime_environment
from taiko_bot.runtime.request_timing import measured


def _db_config() -> Dict[str, Any]:
    if "TAIKO_DA2_RUN_ID" in os.environ:
        raise RuntimeError("Legacy business database is disabled")
    load_runtime_environment()
    user = os.getenv("TAIKO_DB_USER", "").strip()
    password = os.getenv("TAIKO_DB_PASSWORD", "")
    if not user or not password:
        raise RuntimeError("TAIKO_DB_USER and TAIKO_DB_PASSWORD are required")
    return {
        "host": os.getenv("TAIKO_DB_HOST", "127.0.0.1"),
        "port": int(os.getenv("TAIKO_DB_PORT", "3306")),
        "user": user,
        "password": password,
        "database": os.getenv("TAIKO_DB_NAME", "taiko"),
        "charset": "utf8mb4",
        "autocommit": False,
    }


@measured("db.connect")
def get_taiko_db_connection(*, timeout: int | None = None):
    """Only the standalone pre-PG commands require the optional MySQL client."""
    config = _db_config()
    if timeout is not None:
        config.update(connect_timeout=5, read_timeout=timeout, write_timeout=timeout)
    import pymysql

    return pymysql.connect(**config)
