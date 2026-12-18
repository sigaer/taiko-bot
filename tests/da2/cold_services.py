"""Called only from the private acceptance namespace. Do not use host network or real bot tokens."""
from http.client import HTTPConnection
import os
from pathlib import Path
import secrets
import signal
import subprocess
import time


def probe(name, env, viewer):
    if os.readlink("/proc/self/ns/net") == os.readlink("/proc/1/ns/net"):
        raise ValueError("host network forbidden")
    base = Path(os.environ["DA2_COLD_ROOT"]).resolve(strict=True)
    if not base.is_relative_to("/root/da2-window-20261214") or not viewer.is_relative_to(base.parent):
        raise ValueError("private build artifacts required")
    work = base / "runtime"
    subprocess.run(["/usr/sbin/ip", "link", "set", "lo", "up"], check=True)
    env = dict(env, HOME=str(work), TAIKO_RUNTIME_ROOT=str(work), TAIKO_REPO_ROOT=str(work),
               TAIKO_USERDATA_DIR=str(work / "absent"), TAIKO_SONG_PROFILE="center",
               TAIKO_RUNTIME_ENV_FILE=str(work / "absent.env"), TAIKO_BOT_ENV_FILE="/dev/null",
               TAIKO_ANNUAL_SHARE_SECRET=secrets.token_hex(32), TAIKO_ANNUAL_RENDER_SECRET=secrets.token_hex(32),
               NITRO_HOST="127.0.0.1", NITRO_PORT="3100", HOST="127.0.0.1", PORT="37564")
    if name == "bot":
        env["PYTHONPATH"] = ":".join((str(base / "bot"), "/tmp/da2capacitylab/vendor",
                                     "/opt/taiko-bot/current/lib/python3.11/site-packages"))
        args = ["/usr/bin/python3", "-B", "-m", "taiko_bot"]
        port, uri = 37564, "/"
    else:
        args = ["node", ".output/server/index.mjs"]
        port, uri = 3100, "/api/account/profile"
    result = {"service": name, "listening": False}
    with (base / (name + ".log")).open("wb") as log, subprocess.Popen(
        args, cwd=work if name == "bot" else viewer, env=env, start_new_session=True,
        stdout=log, stderr=subprocess.STDOUT
    ) as child:
        try:
            for _ in range(80):
                if child.poll() is not None:
                    result["exit"] = child.returncode
                    break
                time.sleep(0.2)
                client = HTTPConnection("127.0.0.1", port, timeout=2)
                try:
                    client.request("GET", uri)
                    result.update(listening=True, status=client.getresponse().status)
                    if name == "viewer":
                        for method, path in (("GET", "/annual"), ("GET", "/ja/account/version-summary"),
                                             ("GET", "/annual/share/test"), ("POST", "/api/taiko/internal/annual-card"),
                                             ("POST", "/api/account/annual-summaries/annual_2026/build")):
                            with_connection = HTTPConnection("127.0.0.1", port, timeout=3)
                            try:
                                with_connection.request(method, path)
                                status = with_connection.getresponse().status
                                if status != 410:
                                    raise RuntimeError("annual retirement failed: " + path + " " + str(status))
                            finally:
                                with_connection.close()
                        result["annual_410"] = 5
                    time.sleep(2)
                    if child.poll() is not None:
                        raise RuntimeError("early exit")
                    break
                except OSError:
                    continue
                finally:
                    client.close()
        finally:
            if child.poll() is None:
                os.killpg(child.pid, signal.SIGTERM)
                try:
                    child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    os.killpg(child.pid, signal.SIGKILL)
            if child.poll() is None:
                child.wait(timeout=5)
    if result.get("status") != (404 if name == "bot" else 401):
        raise RuntimeError(name + " startup probe failed")
    return result
