"""One bounded, read-only acquisition. Never open a source using a SQLite driver."""

from collections import Counter
from hashlib import sha256, file_digest
import os
import stat


def manifest(entries):
    # Include the family and encoded filename so swapping players does not preserve the seal.
    h = sha256(b"da2-sqlite-v2\0")
    for name, digest in sorted(entries.items()):
        h.update(name.encode() + b"\0" + digest)
    return h.hexdigest()


def discover(portfolio, publications, ledger):
    return {
        "portfolio": sorted(portfolio.glob("player-*.sqlite3")),
        "practice": sorted(publications.glob("*/practice-evidence.sqlite3")),
        "growth": [ledger],
    }


def signature(path):
    s = path.lstat()
    if not stat.S_ISREG(s.st_mode) or s.st_nlink != 1 or path.resolve(strict=True) != path:
        raise ValueError("non-regular source")
    if any(os.path.lexists(str(path) + suffix) for suffix in ("-journal", "-wal", "-shm")):
        raise ValueError("sidecar")
    return s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns


def source(path):
    return os.fdopen(os.open(path, os.O_RDONLY | os.O_NOATIME | os.O_NOFOLLOW), "rb")


def capture(dest, portfolio, publications, ledger, expected, *, approved=None):
    def inventory():
        if approved is None:
            return discover(portfolio, publications, ledger)
        # A limited delta must not enumerate the rest of the live directories.
        return {
            "portfolio": sorted(p for p in approved if p.parent == portfolio and p.match("player-*.sqlite3")),
            "practice": sorted(
                p
                for p in approved
                if p.parent.parent == publications and p.name == "practice-evidence.sqlite3"
            ),
            "growth": [ledger] if ledger is not None and ledger in approved else [],
        }

    groups = inventory()
    if approved is not None and {p for paths in groups.values() for p in paths} != approved:
        raise ValueError("approved source missing")
    if {k: len(v) for k, v in groups.items()} != expected:
        raise ValueError("inventory differs from approved scope")
    if dest.parent.resolve(strict=True) != dest.parent or dest.parent.stat().st_mode & 0o077:
        raise ValueError("private destination required")
    dest.mkdir(mode=0o700)
    totals = Counter()
    first = {p: signature(p) for group in groups.values() for p in group}
    checks = {}
    entries = {}
    for kind, paths in groups.items():
        (dest / kind).mkdir(mode=0o700)
        for path in paths:
            target = dest / kind / (path.parent.name + ".sqlite3" if kind == "practice" else path.name)
            if signature(path) != first[path]:
                raise ValueError("source changed before capture")
            digest = sha256()
            with source(path) as src, open(target, "xb", opener=lambda f, g: os.open(f, g, 0o600)) as out:
                if os.fstat(src.fileno()).st_ino != first[path][1]:
                    raise ValueError("source replaced")
                for block in iter(lambda: src.read(1 << 20), b""):
                    digest.update(block)
                    out.write(block)
                out.flush()
                os.fsync(out.fileno())
            if signature(path) != first[path]:
                raise ValueError("source changed during capture")
            with target.open("rb") as copy:
                if file_digest(copy, "sha256").digest() != digest.digest():
                    raise ValueError("copy mismatch")
            checks[path] = digest.digest()
            entries[target.relative_to(dest).as_posix()] = digest.digest()
            totals[kind] += 1
            totals[kind + "_bytes"] += first[path][2]
    for p, digest in checks.items():
        with source(p) as src:
            if file_digest(src, "sha256").digest() != digest:
                raise ValueError("changed original")
    if inventory() != groups or any(signature(p) != s for p, s in first.items()):
        raise ValueError("inventory changed during capture")
    with open(dest / "sealed", "xb", opener=lambda f, g: os.open(f, g, 0o600)) as f:
        f.write(manifest(entries).encode())
        f.flush()
        os.fsync(f.fileno())
    return dict(totals)
