"""Boot the installed entry point, then reapply the last checkout against persisted state."""

import http.client
import os
from pathlib import Path
import subprocess
import sys
import time

from wave4_probe import BASE, check


def guard(event, args):
    if event == "open" and isinstance(args[0], (str, bytes)):
        path = Path(os.fsdecode(args[0]))
        blocked = (
            path.suffix in {".sqlite", ".sqlite3"}
            or path.is_relative_to("/home/sigaer/taiko")
            or ("userdata" in path.parts and path.suffix == ".json")
        )
    elif event == "socket.connect":
        target = args[1]
        blocked = target[1] == 3306 if isinstance(target, tuple) else "mysql" in str(target)
    else:
        blocked = event == "sqlite3.connect"
    if blocked:
        os._exit(79)


def cold_bot():
    from taiko_bot.makina import collection
    from taiko_bot.makina.collection_catalog import TITLES
    from wave4_business import engine, batches, PLAYER, CLAIM
    from wave4_lifecycle import ledger_check

    root = Path("/tmp/da2")
    root.mkdir(mode=0o700)
    code = f"""import sys,runpy
sys.path[:0]={[str(BASE / s) for s in ("ops", "bot", "lib")]!r}
from wave4_web import guard
sys.addaudithook(guard)
runpy.run_module('taiko_bot',run_name='__main__')"""
    proc = subprocess.Popen(
        [sys.executable, "-IB", "-c", code], cwd=root, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT
    )
    try:
        for _ in range(150):
            check(proc.poll() is None)
            client = http.client.HTTPConnection("127.0.0.1", 37564, timeout=5)
            try:
                client.request("GET", "/")
                check(client.getresponse().status == 404)
                break
            except ConnectionRefusedError:
                time.sleep(0.2)
            finally:
                client.close()
        else:
            raise TimeoutError
        store = batches()
        check(len(store.growth_deliveries(0)) == 1 and store.cursor()[0] == 3)
        check(sum(e["eventType"] == "RecommendationDelivered" for e in store.events()) == 4)
        with engine().ledger.transaction() as tx:
            owned = [title for title in TITLES if title.price == 60 and collection.owned(tx, PLAYER, title)]
            check(len(owned) == 1)
            check(collection.act(tx, PLAYER, "purchase", owned[0].number, CLAIM + 2) == "owned")
        ledger_check()
        check(proc.poll() is None)
        print("Bot cold start, 4 actions, 1 receipt, purchase retry owned, legacy access guard active")
    finally:
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=15)
        check(proc.returncode != 79)
