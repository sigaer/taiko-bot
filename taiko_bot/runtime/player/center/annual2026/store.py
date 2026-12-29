"""The committed PNG is both the issued ticket and its number allocation."""
from fcntl import LOCK_EX, LOCK_NB, flock
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

from taiko_bot.runtime.paths import root
from taiko_bot.runtime.request_timing import count, measured, phase

_ISSUED = re.compile(r"([0-9]{5,})-([a-f0-9]{64})\.png")


def directory() -> Path:
    state = os.environ.get("STATE_DIRECTORY")
    return (Path(state) if state else root()) / "storage" / "taiko2026"


@measured("ticket.lookup")
def _lookup(folder, key):
    last = 0
    for name in os.listdir(folder):
        match = _ISSUED.fullmatch(name)
        if not match:
            continue
        if match[2] == key:
            return folder / name, None
        last = max(last, int(match[1]))
    return None, last + 1


@measured("ticket.read")
def _read(path):
    count("cache.hit")
    return path.read_bytes()


def get_or_issue(target, generate) -> bytes:
    # A merged account must never expose scores from a previously bound member.
    identity = [target.user_id, sorted(target.members)]
    key = sha256(json.dumps(identity).encode()).hexdigest()
    folder = directory()
    folder.mkdir(parents=True, mode=0o700, exist_ok=True)
    lock = os.open(folder, os.O_DIRECTORY | os.O_RDONLY)
    try:
        try:
            flock(lock, LOCK_EX | LOCK_NB)
        except BlockingIOError:
            # Published files are immutable and appear atomically. A repeat
            # reader need not queue behind another player's first render.
            existing, _ = _lookup(folder, key)
            if existing:
                return _read(existing)
            with phase("issue.lock_wait"):
                flock(lock, LOCK_EX)
        # Always recheck after waiting: another request may have issued ours.
        existing, number = _lookup(folder, key)
        if existing:
            return _read(existing)
        count("cache.miss")
        png = generate(number)
        with phase("ticket.save"), NamedTemporaryFile(dir=folder, delete=False) as temp:
            try:
                temp.write(png)
                temp.flush()
                os.fsync(temp.fileno())
                os.replace(temp.name, folder / f"{number:05d}-{key}.png")
                os.fsync(lock)
            finally:
                Path(temp.name).unlink(missing_ok=True)
        return png
    finally:
        os.close(lock)
