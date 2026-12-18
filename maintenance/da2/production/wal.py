"""Atomic local WAL spool. No network or expiration. PostgreSQL retries on nonzero exit."""
import argparse
import hashlib
import os
from pathlib import Path
import pwd
import re
import shutil
import tempfile

DATA = Path("/data/disk/taiko-da2/main")
SPOOL = Path("/var/lib/taiko-da2-wal")


def checksum(file):
    with file.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").digest()


def archive(source, destination):
    with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as tmp:
        try:
            with source.open("rb") as fp:
                shutil.copyfileobj(fp, tmp, 1 << 20)
            tmp.flush()
            os.fsync(tmp.fileno())
            try:
                os.link(tmp.name, destination)
            except FileExistsError:
                if destination.is_symlink() or checksum(destination) != checksum(Path(tmp.name)):
                    raise ValueError("WAL collision")
        finally:
            Path(tmp.name).unlink(missing_ok=True)
    fd = os.open(destination.parent, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def main():
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--scope", choices=["taiko-full"], required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--apply", action="store_true")
    parser.add_argument("name")
    opts = parser.parse_args()
    if not re.fullmatch(r"(?:[0-9A-F]{24}(?:\.[0-9A-F]{8}\.backup|\.partial)?|[0-9A-F]{8}\.history)", opts.name):
        parser.error("invalid segment")
    src = DATA / "pg_wal" / opts.name
    if opts.dry_run:
        print(src, SPOOL / opts.name)
        return
    if (Path.cwd() != DATA or os.getuid() != pwd.getpwnam("taiko-pg").pw_uid
            or SPOOL.resolve(strict=True) != SPOOL or SPOOL.stat().st_uid != os.getuid()
            or SPOOL.stat().st_mode & 0o077 or src.resolve(strict=True) != src or not src.is_file()):
        raise ValueError("unexpected WAL path")
    # Keep required WAL in pg_wal on pressure. Return failure so the archiver retries.
    if not (SPOOL / opts.name).exists():
        if (sum(p.stat().st_size for p in SPOOL.iterdir()) + src.stat().st_size > 6 * 2**30
                or shutil.disk_usage(SPOOL).free < 5 * 2**30):
            raise RuntimeError("Taiko local archive pressure")
    archive(src, SPOOL / opts.name)


if __name__ == "__main__":
    main()
