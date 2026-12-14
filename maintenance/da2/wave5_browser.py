"""Real Chromium over loopback TLS in a transient Viewer unit. No tokens in artifacts."""

import argparse, os, pwd, sys, subprocess, tempfile, time
from pathlib import Path
from urllib.parse import urlsplit
from contextlib import contextmanager
from playwright.sync_api import sync_playwright

BASE = Path("/opt/taiko-da2/wave5-1214")
URL = "https://127.0.0.1:37565"
phase = "scope"


def check(value):
    if not value:
        raise RuntimeError("check")


@contextmanager
def server(cert, key):
    env = dict(os.environ, NITRO_SSL_KEY=key.read_text(), NITRO_SSL_CERT=cert.read_text())
    cmd = [BASE / "node", "--import", BASE / "ops/wave5_guard.mjs", BASE / "server/index.mjs"]
    proc = subprocess.Popen(cmd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        import socket

        for _ in range(160):
            check(proc.poll() is None)
            try:
                with socket.create_connection(("127.0.0.1", 37565), timeout=1):
                    break
            except OSError:
                time.sleep(0.1)
        else:
            raise TimeoutError
        yield
    finally:
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=15)


def request(page, path):
    return page.evaluate(
        """async path=>{const r=await fetch(path,{cache:'no-store'});
        const data=await r.json().catch(()=>({}));return [r.status,data.user?.id??0,data.v1?.length??0,data.v2?.length??0]}""",
        path,
    )


def authenticate(page):
    global phase
    phase = "password-form"
    page.goto(URL + "/account/login", wait_until="domcontentloaded")
    page.locator("#login-identifier").wait_for()
    page.wait_for_function("document.querySelector('#__nuxt')?.__vue_app__ != null")
    page.fill("#login-identifier", "wave5_user")
    page.fill("#login-password", (Path(os.environ["CREDENTIALS_DIRECTORY"]) / "qa-password").read_text())
    phase = "login"
    with page.expect_response("**/api/account/auth/login") as login:
        page.locator("form button[type=submit]").first.click()
    check(login.value.status == 200)
    phase = "profile"
    page.wait_for_url("**/account/profile**", wait_until="domcontentloaded")
    page.wait_for_load_state("networkidle", timeout=15000)
    cookie = next(c for c in page.context.cookies() if c["name"] == "stv_session")
    check(cookie["httpOnly"] and cookie["secure"] and cookie["sameSite"] == "Lax")
    check(request(page, "/api/account/auth/me")[:2] == [200, 55001])
    check(request(page, "/api/account/profile")[:2] == [200, 55001])
    print("Chromium TLS password form, redirect, Secure HttpOnly SameSite=Lax, profile authenticated")


def routes(page):
    global phase
    phase = "navigation"
    for path in (BASE / "ops/wave5_routes.txt").read_text().splitlines():
        check(path.startswith("/") and not path.startswith("//") and "?" not in path)
        failures = set()
        errors = []

        def response(r):
            if r.status >= 400 and r.request.resource_type in ("xhr", "fetch", "script", "stylesheet"):
                failures.add(str(r.status) + "@" + urlsplit(r.url).path[:100])

        def error(_):
            errors.append(1)

        page.on("response", response)
        page.on("pageerror", error)
        try:
            res = page.goto(URL + path, wait_until="domcontentloaded", timeout=12000)
            if path == "/grade":
                page.wait_for_url("**/grade/2026/**", timeout=10000)
            page.wait_for_timeout(600)
            content = page.evaluate("document.body.innerText.trim().length")
            print(
                "page",
                path,
                res.status,
                urlsplit(page.url).path,
                content,
                len(errors),
                ",".join(sorted(failures)) or "-",
            )
        except Exception as exc:
            print("page", path, 0, "-", 0, 0, type(exc).__name__)
        finally:
            page.remove_listener("response", response)
            page.remove_listener("pageerror", error)


def main():
    global phase
    p = argparse.ArgumentParser(allow_abbrev=False)
    p.add_argument("--scope", choices=["taiko-full"], required=True)
    m = p.add_mutually_exclusive_group(required=True)
    m.add_argument("--dry-run", action="store_true")
    m.add_argument("--apply", action="store_true")
    if p.parse_args().dry_run:
        return
    check(os.getuid() == pwd.getpwnam("taiko-viewer").pw_uid and sys.flags.isolated)
    check(
        os.environ["TAIKO_DA2_RUN_ID"] == "b19487b5-992e-466c-8851-c7fab839db21"
        and os.environ["TAIKO_DA2_WRITE_TRIAL"] == "wave5"
    )
    check(
        os.environ["TAIKO_DA2_SERVICE"] == "viewer"
        and os.environ["DA2_CASE"] in ("w5-site", "w5-auth", "w5-sample")
    )
    check(Path("/etc/taiko-da2/maintenance").exists() and os.environ["NITRO_HOST"] == "127.0.0.1")
    check(
        set(os.listdir("/sys/class/net")) == {"lo"}
        and not os.access("/home/sigaer", os.X_OK)
        and not os.access("/run/mysqld", os.X_OK)
        and not os.access("/tmp/mysql.sock", os.F_OK)
    )
    with tempfile.TemporaryDirectory() as root, sync_playwright() as pw:
        cert, key = Path(root) / "cert", Path(root) / "key"
        subprocess.run(
            [
                "openssl",
                "req",
                "-x509",
                "-newkey",
                "rsa:2048",
                "-nodes",
                "-keyout",
                key,
                "-out",
                cert,
                "-days",
                "1",
                "-subj",
                "/CN=127.0.0.1",
                "-addext",
                "subjectAltName=IP:127.0.0.1",
            ],
            stderr=subprocess.DEVNULL,
            check=True,
        )
        phase = "chromium"
        browser = pw.chromium.launch(
            executable_path="/usr/bin/chromium",
            args=["--disable-dev-shm-usage", "--disable-background-networking"],
        )
        ctx = browser.new_context(ignore_https_errors=True, service_workers="block", locale="zh-CN")
        ctx.route(
            "**/*",
            lambda route: route.continue_() if route.request.url.startswith(URL + "/") else route.abort(),
        )
        page = ctx.new_page()
        page.set_default_timeout(12000)

        def api(r):
            if r.status >= 400 and "/api/" in r.url:
                print("API", r.status, urlsplit(r.url).path[:110])

        page.on("response", api)
        phase = "nuxt"
        with server(cert, key):
            authenticate(page)
            if os.environ["DA2_CASE"] == "w5-site":
                phase = "public datasets"
                awaitable = """async()=> {
                  const r=await fetch('/api/taiko/manifest');
                  if (!r.ok) return [r.status,0,0,0];
                  const result=await r.json();
                  let verified=0;
                  for (const [key,meta] of Object.entries(result.datasets)) {
                    const res=await fetch('/api/taiko/data/'+key);
                    if(!res.ok)continue;
                    const data=await res.arrayBuffer();
                    const sha=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',data)),v=>v.toString(16).padStart(2,'0')).join('');
                    if(sha===meta.sha256 && data.byteLength===meta.size)verified++;
                  }
                  return [r.status,Object.keys(result.datasets).length,verified,Object.keys(result.resources).length];
                }"""
                print("manifest status datasets verified packages", page.evaluate(awaitable))
                for api in (
                    "/api/content/community/chart-activity",
                    "/api/account/developer",
                    "/api/forum/users/55001",
                    "/api/support/tickets",
                    "/api/account/progress/options",
                    "/api/content/songs/1156/timeline",
                    "/api/account/charts/1156/4/ugc/me",
                    "/api/forum/threads/55001",
                ):
                    print("endpoint", api, request(page, api)[0])
                routes(ctx.new_page())
            elif os.environ["DA2_CASE"] == "w5-sample":
                from io import BytesIO
                from zipfile import ZipFile

                phase = "chart"
                for route in ("/grade", "/ourtaikoview/1156/4"):
                    test = ctx.new_page()
                    res = test.goto(URL + route, wait_until="networkidle", timeout=25000)
                    print("sample", route, res.status, urlsplit(test.url).path)
                    check(res.status == 200)
                    test.close()
                download = ctx.request.get(URL + "/api/content/songs/1156/tja-package", timeout=30000)
                print("practice archive", download.status)
                check(download.status == 200)
                with ZipFile(BytesIO(download.body())) as archive:
                    check(
                        archive.testzip() is None
                        and {Path(n).suffix for n in archive.namelist()} == {".ogg", ".tja"}
                    )
                check(
                    page.evaluate(
                        """async()=>{const r=await fetch('/api/content/songs/1156/timeline');return r.ok && !!(await r.json()).timeline}"""
                    )
                )
                print("TJA timeline and audio archive verified")
            else:
                phase = "relationships"
                for scope in ("blocked", "following", "followers"):
                    check(request(page, "/api/forum/relationships?scope=" + scope)[0] == 200)
                phase = "rating"
                print("RT", request(page, "/api/tools/rt-calculator?songId=1156"))
        phase = "restart"
        with server(cert, key):
            second = ctx.new_page()
            second.goto(URL + "/account/profile", wait_until="domcontentloaded")
            check(request(second, "/api/account/auth/me")[:2] == [200, 55001])
            print("new tab, restarted Nuxt, same authenticated identity")
            phase = "logout"
            second.set_default_timeout(12000)
            second.wait_for_function("document.querySelector('#__nuxt')?.__vue_app__ != null")
            second.wait_for_load_state("networkidle", timeout=15000)
            button = second.locator(".ras__out button")
            print("profile sign-out controls", button.count())
            with second.expect_response(
                lambda r: urlsplit(r.url).path == "/api/account/auth/logout", timeout=12000
            ) as response:
                button.first.click()
            check(response.value.status == 200)
            print("profile logout button")
            check(request(page, "/api/account/profile")[0] == 401)
            check(not any(c["name"] == "stv_session" for c in ctx.cookies()))
            print("logout invalidated first tab and browser cookie")
        browser.close()
        audit = Path("/tmp/wave5-legacy")
        print("legacy guard", audit.read_text().strip() if audit.exists() else "no denied operations")
        check(not audit.exists())


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        import traceback

        print(
            "HOLD",
            phase,
            type(e).__name__,
            [f.lineno for f in traceback.extract_tb(e.__traceback__) if f.filename == __file__],
        )
        sys.exit(1)
