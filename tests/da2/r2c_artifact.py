"""Read-only smoke test of an extracted R2 Bot under a non-owner interpreter.

Run with -IB and a clean environment. Pass a package directory ending in /bot
and the runtime directory providing lib/ and ops/. Use --first-rollout only
before the calendar becomes immutable. No Bot entry point runs.
"""
import argparse
import base64
import csv
from hashlib import sha256
from importlib import import_module
import json
import os
from pathlib import Path
import sys
import time


def _readonly(event, args):
    if (event == "subprocess.Popen" and args[0] in ("/sbin/ldconfig", "/usr/sbin/ldconfig")
            and list(args[1]) == [args[0], "-p"]):
        # ctypes.util.find_library("zstd") reads the system library list.
        return
    if event in ("socket.connect", "socket.bind", "psycopg2.connect", "subprocess.Popen"):
        raise RuntimeError(f"unexpected side effect during package check: {event}")


def verify(bot, runtime, *, first_rollout=False):
    if not sys.flags.isolated or not sys.dont_write_bytecode or os.geteuid() == 0:
        raise SystemExit("Use a non-owner interpreter with -IB")
    if not __debug__:
        raise SystemExit("Do not disable assertions")
    sys.addaudithook(_readonly)
    files = {}
    for path in [bot, *bot.rglob("*")]:
        assert not path.is_symlink() and not os.access(path, os.W_OK), path
        if path.is_dir():
            assert os.access(path, os.R_OK | os.X_OK), path
        else:
            assert path.is_file(), path
            data = path.read_bytes()
            checksum = base64.urlsafe_b64encode(sha256(data).digest()).rstrip(b"=").decode()
            files[path.relative_to(bot).as_posix()] = ("sha256=" + checksum, str(len(data)))

    record, = bot.glob("taiko_bot-*.dist-info/RECORD")
    entries = set()
    for name, digest, size in csv.reader(record.read_text().splitlines()):
        assert name not in entries and name in files, name
        entries.add(name)
        if name == record.relative_to(bot).as_posix():
            assert (digest, size) == ("", "")
        else:
            assert files[name] == (digest, size), name

    outside = str(bot.parent / "no-runtime-data")
    assert not Path(outside).exists()
    os.environ.update(TAIKO_RUNTIME_ROOT=outside, TAIKO_USERDATA_DIR=outside,
                      TAIKO_CENTER_ROOT=outside, TAIKO_RUNTIME_ENV_FILE=outside)
    sys.path[:0] = list(map(str, [bot, runtime / "lib", runtime / "ops"]))
    modules = ["da2.ops.growth_upgrade", "taiko_application", "sakura_command_routing",
               "taiko_store.reader", "taiko_store.score_delta",
               "taiko_bot.runtime.player.center.userdata_storage", "taiko_bot.services.sync_dispatch_server",
               "taiko_bot.runtime.player.makina", "taiko_bot.makina.presentation.image",
               "taiko_bot.makina.engine", "taiko_bot.makina.service",
               "taiko_bot.makina.release_calendar", "taiko_bot.makina.economy"]
    for name in modules:
        path = Path(import_module(name).__file__).resolve().relative_to(bot).as_posix()
        assert path in files and (name.split(".")[0] in ("taiko_application", "sakura_command_routing")
                                  or path in entries), path
    from da2.ops import growth_upgrade as growth
    from taiko_bot.makina import bond_catalog, chapters, economy, goal_rewards, release_calendar, wardrobe_catalog
    from taiko_bot.makina.presentation.image import available_font, render_text_image
    from taiko_bot.makina.presentation.models import RenderedReply
    from PIL import Image

    scripts = growth.migration_scripts("growth", growth.DDL)
    assert len(scripts) == growth.GROWTH_RUNTIME_VERSION == 11
    assert economy.load_rules()["normalized_scale"] == 100
    if first_rollout:
        release_calendar.preflight(time.time())
    anchor = release_calendar.ANCHOR
    assert release_calendar.preflight(anchor - 1) == release_calendar.STARTS
    for tick in (anchor, anchor + 1):
        try:
            release_calendar.preflight(tick)
        except ValueError:
            pass
        else:
            raise AssertionError("late first rollout was not rejected")
    assert goal_rewards.TABLES[0][0] == release_calendar.monday("2026-12-21")
    assert bond_catalog.table(anchor - release_calendar.WEEK) is None
    assert bond_catalog.table(anchor)["starts"] == release_calendar.STARTS
    assert len(wardrobe_catalog.THEMES) == 5
    for index, theme in enumerate(wardrobe_catalog.THEMES, 1):
        assert (theme.start, theme.end) == chapters.season_bounds(index)
        assert theme.start == release_calendar.season_start(index)
    font = available_font(outside)
    png = render_text_image(RenderedReply("自主练习\n你喜欢的曲子也能一起练。"), font)
    length = png.getbuffer().nbytes
    with Image.open(png) as image:
        assert image.format == "PNG"
        image.load()
    print(json.dumps(dict(files=len(files), record=len(entries), modules=len(modules),
                          font=font.name, png_bytes=length,
                          growth=len(scripts), anchor=release_calendar.STARTS, first_rollout=first_rollout,
                          seasons=[t.start for t in wardrobe_catalog.THEMES],
                          version=record.parent.name, uid=os.geteuid()), sort_keys=True))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bot", type=Path)
    parser.add_argument("runtime", type=Path)
    parser.add_argument("--first-rollout", action="store_true", help="require an unreleased future Monday")
    args = parser.parse_args()
    verify(args.bot.resolve(strict=True), args.runtime.resolve(strict=True), first_rollout=args.first_rollout)
