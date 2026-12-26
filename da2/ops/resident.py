"""Pinned services. Only the live message process can use the host network."""
import os
import pwd
import signal
import threading
import time

from .production import acceptance, pool, settings, target, DATABASE


def check_identity(service):
    role, run, _, pin = settings()
    live = service == "bot" and os.getenv("TAIKO_MESSAGE_MODE") == "live"
    # Only the live Bot uses the root OS account. Practice also has role bot.
    expected_uid = 0 if live else pwd.getpwnam("taiko-" + role).pw_uid
    if (role != service or not pin or target() != DATABASE or os.geteuid() != expected_uid
            or os.environ.get("TAIKO_DA2_INTERNAL_RUN") != run or os.environ.get("HOST") != "127.0.0.1"
            or os.access("/home/sigaer", os.X_OK) or os.access("/run/mysqld", os.X_OK)
            or (not live and set(os.listdir("/sys/class/net")) != {"lo"})):
        raise RuntimeError("invalid internal service boundary")


def review_sync():
    # An interrupted upstream acquisition may have succeeded. Never redispatch automatically.
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    previous = None
    while not stop.is_set():
        with acceptance("score") as cur:
            cur.execute("""SELECT count(*) FROM score.outbox WHERE kind='score.acquire'
               AND status<>'delivered' AND aggregate_id LIKE %s""", ("score-sync/" + settings()[1] + "/%",))
            count = cur.fetchone()[0]
        if count != previous:
            print("unconfirmed acquisitions", count, "upstream disabled", flush=True)
            previous = count
        stop.wait(30)


def ready(service):
    from .access import BUDGET
    check_identity(service)
    if service == "bot" and os.getenv("TAIKO_MESSAGE_MODE") == "live":
        # Hold score and growth leases while independently rechecking the
        # binding or catalog. Other bot-role clients keep their single idle
        # connection, including short-lived score and maintenance tools.
        pool(retain=3)
    for domain in BUDGET[service][1]:
        with acceptance(domain) as cur:
            cur.execute("SELECT 1")
    print("ready", service, len(BUDGET[service][1]), "domains", flush=True)


def main():
    service = os.environ["TAIKO_DA2_SERVICE"]
    ready(service)
    if service == "sync":
        return review_sync()
    if service == "bot":
        from taiko_bot.bootstrap import main as bot
        return bot()
    from .publication_pump import serve
    last = 0

    def report(done, failed):
        nonlocal last
        if done or failed or time.monotonic() - last >= 300:
            last = time.monotonic()
            print(service, "completed", done, "deferred", failed, flush=True)

    serve(service, report)
