"""The committed PNG is both the issued ticket and its number allocation."""
from fcntl import LOCK_EX, flock
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

from taiko_bot.runtime.paths import root

_ISSUED = re.compile(r"([0-9]{5,})-([a-f0-9]{64})\.png")


def directory() -> Path:
    state = os.environ.get("STATE_DIRECTORY")
    return (Path(state) if state else root()) / "storage" / "taiko2026"


def get_or_issue(target, generate) -> bytes:
    # A merged account must never expose scores from a previously bound member.
    identity = [target.user_id, sorted(target.members)]
    key = sha256(json.dumps(identity).encode()).hexdigest()
    folder = directory()
    folder.mkdir(parents=True, mode=0o700, exist_ok=True)
    lock = os.open(folder, os.O_DIRECTORY | os.O_RDONLY)
    try:
        flock(lock, LOCK_EX)
        last = 0
        for name in os.listdir(lock):
            match = _ISSUED.fullmatch(name)
            if not match:
                continue
            if match[2] == key:
                return (folder / name).read_bytes()
            last = max(last, int(match[1]))

        number = last + 1
        png = generate(number)
        with NamedTemporaryFile(dir=folder, delete=False) as temp:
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
