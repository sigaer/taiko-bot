"""Private-network loopback only, fresh application process with hidden legacy roots."""

import argparse
import http.client
import os
from pathlib import Path
import pwd
import subprocess
import sys
import time
import json

BASE = Path("/opt/taiko-da2/wave3-1214")


def main():
    p = argparse.ArgumentParser(allow_abbrev=False)
    p.add_argument("--scope", choices=["taiko-full"], required=True)
    m = p.add_mutually_exclusive_group(required=True)
    m.add_argument("--dry-run", action="store_true")
    m.add_argument("--apply", action="store_true")
    if not p.parse_args().apply:
        return
    name = os.environ["TAIKO_DA2_SERVICE"]
    if (
        name not in ("bot", "viewer")
        or os.getuid() != pwd.getpwnam("taiko-" + name).pw_uid
        or os.environ["TAIKO_DA2_MODE"] != "production"
        or os.access("/home/sigaer", os.X_OK)
        or os.access("/run/mysqld", os.X_OK)
        or os.environ["HOST"] != "127.0.0.1"
        or set(os.listdir("/sys/class/net")) != {"lo"}
    ):
        raise ValueError("unsafe cold start")
    root = Path("/tmp/da2")
    root.mkdir(mode=0o700)
    if name == "bot":
        cmd = [
            sys.executable,
            "-IB",
            "-c",
            f"import sys,runpy;sys.path[:0]={[str(BASE / 'bot'), str(BASE / 'lib')]!r};runpy.run_module('taiko_bot',run_name='__main__')",
        ]
        checks = [("/", 404)]
        port = 37564
    else:
        cmd = [str(BASE / "node"), str(BASE / "viewer-build/index.mjs")]
        checks = [
            ("/api/account/profile", 401),
            ("/annual", 410),
            ("/api/forum/home", 200),
            ("/api/forum/threads?pageSize=3&includeHidden=1", 200),
            ("/api/forum/threads/1", 200),
            ("/api/forum/threads?scope=history", 401),
        ]
        port = 37565
    proc = subprocess.Popen(cmd, cwd=root, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
    try:
        for route, expected in checks:
            for _ in range(150):
                if proc.poll() is not None:
                    raise ValueError("application exited")
                client = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
                try:
                    client.request("GET", route)
                    response = client.getresponse()
                    print("loopback", name, route, response.status)
                    if response.status != expected:
                        raise ValueError("unexpected response")
                    if expected == 200:
                        body = json.loads(response.read(2097152))
                        if route.endswith("/home"):
                            if (
                                len(body["sections"]) != 9
                                or not body["featuredThreads"]
                                or body["currentUser"] is not None
                            ):
                                raise ValueError("forum home")
                        elif "?" in route:
                            if (
                                body["total"] != 343
                                or len(body["items"]) != 3
                                or any(x["status"] != "published" for x in body["items"])
                            ):
                                raise ValueError("visibility")
                        elif body["id"] != 1 or not isinstance(body["posts"], list):
                            raise ValueError("thread")
                        print("forum response verified")
                    break
                except ConnectionRefusedError:
                    time.sleep(0.2)
                finally:
                    client.close()
            else:
                raise TimeoutError
    finally:
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=15)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print("cold", type(e).__name__, e.__traceback__.tb_next.tb_lineno)
        sys.exit(1)
