"""Reapply Taiko-only read-only mounts early at boot. Does not release maintenance."""
import argparse
import os
from pathlib import Path
import subprocess

ROOT = Path("/home/sigaer/taiko")
SOURCES = [ROOT / p for p in ("config.json", "userdata", "storage/makina",
           "storage/data/feature_handler", "songs", "data")]
SOURCES.append(Path("/home/sigaer/.taiko-owner-review/BOT-R2.2/段位样式/状态"))


def main():
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--scope", choices=["taiko-full"], required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if not any(Path("/etc/taiko-da2", p).is_file() for p in ("maintenance", "accepted-run.env")):
        parser.error("DA2 protection inactive")
    for path in SOURCES:
        if path.resolve(strict=True) != path or not (path.is_file() or path.is_dir()):
            parser.error("source path changed")
    for path in SOURCES:
        if os.statvfs(path).f_flag & os.ST_RDONLY:
            print(path.name, "read-only")
            continue
        if not args.apply:
            print(path.name, "needs read-only mount")
            continue
        if subprocess.run(["/usr/bin/mountpoint", "-q", str(path)]).returncode != 32:
            parser.error("unexpected writable mount")
        subprocess.run(["/usr/bin/mount", "--bind", str(path), str(path)], check=True)
        subprocess.run(["/usr/bin/mount", "-o", "remount,bind,ro", str(path)], check=True)
        if not os.statvfs(path).f_flag & os.ST_RDONLY:
            parser.error("freeze failed")


if __name__ == "__main__":
    main()
