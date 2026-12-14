"""Reversible vhost overlay. No on-disk changes to shared Nginx configuration."""
from pathlib import Path
import os
import subprocess

from policy import require, digest
import fences

BASE = Path("/www/server/panel/vhost/nginx")
TMP = Path("/run/taiko-da2-vhosts")
NGINX = "/www/server/nginx/sbin/nginx"
CONF = "/www/server/nginx/conf/nginx.conf"
SITES = {
    "viewer": ("html_viewer.sakura-bot.cn.conf", "viewer.sakura-bot.cn", 1),
    "forum": ("forum.sakura-bot.cn.conf", "forum.sakura-bot.cn", 2),
    "upload": ("upload.sakura-bot.cn.conf", "upload.sakura-bot.cn", 1),
    "sakura": ("html_sakura-bot.cn.conf", "sakura-bot.cn", 1),
}


def run(*args):
    subprocess.run(args, check=True, timeout=20, env={"PATH": "/usr/bin:/bin:/usr/sbin:/sbin"})


def render():
    result = {}
    for key, (name, host, count) in SITES.items():
        path = BASE / name
        require(path.resolve(strict=True) == path and path.is_file(), "invalid vhost")
        text = path.read_text()
        line = "server_name " + host + ";"
        require(text.count(line) == count and "taiko_da2" not in text and "418" not in text,
                "unexpected vhost rules")
        snippet = (Path(__file__).parent / "edge" / (key + ".inc")).read_text()
        result[path] = text.replace(line, line + "\n" + snippet)
    return result


def overlay(undo, apply):
    pid = int(Path("/www/server/nginx/logs/nginx.pid").read_text())
    require(os.readlink(f"/proc/{pid}/exe") == NGINX and
            CONF.encode() in Path(f"/proc/{pid}/cmdline").read_bytes(), "unexpected Nginx master")
    require(not os.path.lexists(fences.OPEN) or undo, "edge must be closed")
    if undo:
        require(fences.OPEN.is_file() and fences.OPEN.read_bytes() == fences.TOKEN, "edge release required")
        result = {BASE / name: "" for name, _, _ in SITES.values()}
        for path in result:
            require(path.samefile(TMP / path.name), "unowned mount")
    else:
        result = render()
        require(not os.path.lexists(TMP), "existing vhost stage")
    for path, data in result.items():
        print(path.name, digest(path.read_bytes()), digest(data.encode()) if data else "restore")
    if not apply:
        return
    require(os.geteuid() == 0, "root required")
    run(NGINX, "-t", "-c", CONF)
    changed = []
    if not undo:
        TMP.mkdir(mode=0o700)
    try:
        for path, data in result.items():
            temp = TMP / path.name
            if undo:
                run("/usr/bin/umount", str(path))
            else:
                temp.write_text(data)
                run("/usr/bin/mount", "--bind", str(temp), str(path))
            changed.append(path)
        run(NGINX, "-t", "-c", CONF)
        run(NGINX, "-c", CONF, "-s", "reload")
    except Exception:
        for path in reversed(changed):
            if undo:
                run("/usr/bin/mount", "--bind", str(TMP / path.name), str(path))
            else:
                run("/usr/bin/umount", str(path))
        raise
