"""Refresh the official catalog on demand, sharing one interval across services."""
import logging
import os
import select
import socket
import sys
import time

from da2 import runtime, wahlap

NAME = 'title_catalog_cache.json'
RELATIONS = 'title_song_relations.json'
WIKI = 'title_wikitable.json'
log = logging.getLogger(__name__)


def title_documents(cur, payload, titles, *, rebuild):
    from da2 import catalog_store
    from da2.catalog_daily import title_relations
    from da2.slim import catalog as slim_catalog

    changed = payload["titles"] != titles
    if not changed and not rebuild:
        return {}
    current = catalog_store.read_shared_documents(cur, [WIKI, RELATIONS])
    songs, _ = slim_catalog.catalogue_rows(cur)
    directory = {"titles": titles}
    relations = title_relations(directory, songs, current[WIKI])
    documents = {NAME: directory} if changed else {}
    # An on-demand check must not create a release just to update a timestamp.
    old = current[RELATIONS]
    if relations != dict(old, generated_at=relations["generated_at"]):
        documents[RELATIONS] = relations
    return documents


def refresh(fetch, *, rebuild=False):
    with runtime.session("score", readonly=True) as cur:
        token = wahlap.active_login(cur)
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
        if current != before:
            return "current", len(payload["titles"])
        documents = title_documents(cur, payload, titles, rebuild=rebuild)
        if not documents:
            return "current", len(titles)
        from da2.slim import catalog as slim_catalog
        core_revision = slim_catalog.core_revision(cur)
        # Never overwrite a concurrent daily refresh. Use the same catalog transaction.
        from .. import catalog_store
        catalog_store.write_shared_documents(cur, documents)
        cur.execute("SELECT da2_catalog.publish_release(%s,%s)", (parent, core_revision))
        cur.execute("SELECT catalog.refresh_growth_model_slim(%s)", (core_revision,))
    return "published", len(titles)


def serve():
    from taiko_bot.services.title_catalog import TITLE_REFRESH_SECONDS, fetch_title_catalog_items

    if int(os.environ.get('LISTEN_PID', '0')) != os.getpid() or os.environ.get('LISTEN_FDS') != "1":
        raise RuntimeError("Title socket required")
    # The daily publisher installs the same reviewed resolver here.
    sys.path.insert(0, "/opt/taiko-da2/publisher/production")
    with socket.socket(fileno=3) as listener:
        rebuild = True
        retry = False
        next_attempt = 0
        while True:
            # After an outage retry even without a page visit. Leave the shared
            # systemd listener in its original blocking mode across restarts.
            timeout = max(0, next_attempt - time.monotonic()) if retry else None
            ready, _, _ = select.select([listener], [], [], timeout)
            conn = listener.accept()[0] if ready else None
            now = time.monotonic()
            if now >= next_attempt:
                next_attempt = now + TITLE_REFRESH_SECONDS
                try:
                    status, count = refresh(fetch_title_catalog_items, rebuild=rebuild)
                    rebuild = retry = False
                    print("Official titles", status, count, flush=True)
                except wahlap.UpstreamError:
                    if not retry:
                        log.warning("Wahlap login expired; waiting for renewal, keeping confirmed titles")
                    retry = True
                except Exception as exc:
                    retry = True
                    log.warning("Keeping last confirmed title catalog (%s)", type(exc).__name__)
            if conn is not None:
                with conn:
                    try:
                        conn.sendall(b"ok")
                    except OSError:
                        pass


if __name__ == "__main__":
    serve()
