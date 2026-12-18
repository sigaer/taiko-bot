"""Only the dedicated edge switch and the reviewed Taiko cron entry."""
import os
from pathlib import Path
import stat

import host
from policy import digest, require

OPEN = Path("/run/taiko-da2-edge.open")
HELD = Path("/etc/cron.d/.taiko-admin-backup.da2")
TOKEN = b"taiko-full\n"


def edge(opened):
    if os.path.lexists(OPEN):
        info = OPEN.lstat()
        require(stat.S_ISREG(info.st_mode) and info.st_uid == 0 and info.st_nlink == 1
                and info.st_mode & 0o022 == 0 and OPEN.read_bytes() == TOKEN, "foreign edge marker")
        if not opened:
            OPEN.unlink()
    elif opened:
        with open(OPEN, "xb", opener=lambda path, flags: os.open(path, flags, 0o600)) as f:
            f.write(TOKEN)


def check_cron(path):
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_uid == 0 and info.st_mode & 0o022 == 0,
            "unexpected cron file")
    data = path.read_bytes()
    lines = [line for line in data.splitlines() if line.strip() and not line.strip().startswith(b"#")]
    require(len(lines) == 1 and lines[0].startswith(
        b"15 4 * * * root /opt/taiko-bot/current/bin/python -I -m taiko_bot.cli.taiko_admin_backup "),
        "unexpected cron task")
    return digest(data)


def cron(held, expected):
    # Same directory. Never overwrite another file. Resume safely after link-before-unlink.
    src, dst = (host.CRON, HELD) if held else (HELD, host.CRON)
    if os.path.lexists(src):
        require(check_cron(src) == expected, "cron changed")
        if not os.path.lexists(dst):
            os.link(src, dst, follow_symlinks=False)
        require(not dst.is_symlink() and src.samefile(dst) and src.stat().st_nlink == 2, "cron collision")
        src.unlink()
    require(check_cron(dst) == expected and dst.stat().st_nlink == 1, "cron state")
