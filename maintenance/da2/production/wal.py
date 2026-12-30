"""Atomic local WAL spool. No network or expiration. PostgreSQL retries on nonzero exit."""
import argparse
import gzip
import hashlib
import os
from pathlib import Path
import pwd
import re
import shutil
import tempfile

DATA = Path("/data/disk/taiko-da2/main")
SPOOL = Path("/var/lib/taiko-da2-wal")
LIMIT = 6 * 2**30
FLOOR = 5 * 2**30


def checksum(file, *, compressed=False):
    with (gzip.open(file, "rb") if compressed else file.open("rb")) as stream:
        return hashlib.file_digest(stream, "sha256").digest()


def archive(source, destination):
    """Publish a complete gzip member without replacing an earlier archive."""
    if destination.is_symlink() or destination.suffix != ".gz":
        raise ValueError("unexpected WAL destination")
    if destination.exists():
        if not destination.is_file() or checksum(destination, compressed=True) != checksum(source):
            raise ValueError("WAL collision")
    else:
        if shutil.disk_usage(destination.parent).free < FLOOR + source.stat().st_size:
            raise RuntimeError("Taiko local archive pressure")
        with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as tmp:
            path = Path(tmp.name)
            try:
                with source.open("rb") as fp, gzip.GzipFile(
                    filename="", fileobj=tmp, mode="wb", compresslevel=1, mtime=0
                ) as packed:
                    shutil.copyfileobj(fp, packed, 1 << 20)
                tmp.flush()
                os.fsync(tmp.fileno())
                # The temporary file is already included in the on-disk total.
                if sum(p.stat().st_size for p in destination.parent.iterdir()) > LIMIT:
                    raise RuntimeError("Taiko local archive pressure")
                if checksum(path, compressed=True) != checksum(source):
                    raise ValueError("WAL compression verification failed")
                os.link(path, destination)
            finally:
                path.unlink(missing_ok=True)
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
    destination = SPOOL / (opts.name + ".gz")
    if opts.dry_run:
        print(src, destination)
        return
    if (Path.cwd() != DATA or os.getuid() != pwd.getpwnam("taiko-pg").pw_uid
            or SPOOL.resolve(strict=True) != SPOOL or SPOOL.stat().st_uid != os.getuid()
            or SPOOL.stat().st_mode & 0o077 or src.resolve(strict=True) != src or not src.is_file()):
        raise ValueError("unexpected WAL path")
    archive(src, destination)


if __name__ == "__main__":
    main()
