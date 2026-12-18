"""Refresh the official catalog on demand, sharing one interval across services."""
import json
import logging
import os
import socket
import time

from da2 import runtime, wahlap

NAME = 'title_catalog_cache.json'
log = logging.getLogger(__name__)


def refresh(fetch):
    with runtime.session("score", readonly=True) as cur:
        token = wahlap.latest(cur)
    with runtime.session("catalog", readonly=True) as cur:
        cur.execute("SELECT digest FROM da2_catalog.shared_dataset WHERE name=%s", (NAME,))
        before, = cur.fetchone()
    titles = fetch(token=token)
    if not titles:
        raise ValueError("Incomplete title response")
    with runtime.session("catalog") as cur:
        cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", ("titles/" + runtime.run_id(),))
        cur.execute("SELECT revision FROM catalog.release WHERE run_id=%s", (runtime.run_id(),))
        parent, = cur.fetchone()
        cur.execute("SELECT digest,attributes FROM da2_catalog.shared_dataset JOIN da2_catalog.shared_item USING(name) "
                    "WHERE name=%s AND ordinal=0", (NAME,))
        current, payload = cur.fetchone()
        if current != before or payload["titles"] == titles:
            return "current", len(payload["titles"])
        from da2.slim import catalog as slim_catalog
        core_revision = slim_catalog.core_revision(cur)
        # Never overwrite a concurrent daily refresh. Use the same catalog transaction.
        body = json.dumps({"titles": titles}, ensure_ascii=False, separators=(",", ":")).encode()
        cur.execute("SELECT catalog.publish_daily_slim(%s,%s,%s,NULL,%s)",
                    (parent, [NAME], [body], core_revision))
        from .. import catalog_store
        catalog_store.copy_shared_from_legacy(cur, runtime.run_id(), [NAME])
        cur.execute("SELECT catalog.refresh_growth_model_slim(%s)", (core_revision,))
    return "published", len(titles)


def serve():
    from taiko_bot.services.title_catalog import TITLE_REFRESH_SECONDS, fetch_title_catalog_items

    if int(os.environ.get('LISTEN_PID', '0')) != os.getpid() or os.environ.get('LISTEN_FDS') != "1":
        raise RuntimeError("Title socket required")
    with socket.socket(fileno=3) as listener:
        next_attempt = 0
        while True:
            conn, _ = listener.accept()
            with conn:
                now = time.monotonic()
                if now >= next_attempt:
                    next_attempt = now + TITLE_REFRESH_SECONDS
                    try:
                        status, count = refresh(fetch_title_catalog_items)
                        print("Official titles", status, count, flush=True)
                    except Exception as exc:
                        log.warning("Keeping last confirmed title catalog (%s)", type(exc).__name__)
                try:
                    conn.sendall(b"ok")
                except OSError:
                    pass


if __name__ == "__main__":
    serve()
