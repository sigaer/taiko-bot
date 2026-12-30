"""Temporary, unpublished backup attempts. Only the rotation lock holder may reset one."""
from itertools import chain
import os
import re
import shutil
import stat

PENDING = '.pending'


def prepare_workspace(root):
    """Keep failed attempts for diagnostics until retry, outside the published base.

    A stalled restore may still be using its data directory. Refuse to clean
    anything ambiguous, including stale PID files, links and mounted subtrees.
    """
    work = root / PENDING
    work.mkdir(mode=0o700, exist_ok=True)
    if (work.resolve(strict=True) != work or work.is_mount()
            or work.stat().st_uid != os.getuid() or work.stat().st_mode & 0o077):
        raise RuntimeError('unsafe backup workspace')
    entries = list(work.iterdir())
    for entry in entries:
        if entry.name == 'pointer.tmp' and entry.is_file():
            continue
        if not (re.fullmatch(r'base-[0-9a-f]{32}|verify-[a-z0-9_]{8}', entry.name) and entry.is_dir()):
            raise RuntimeError('unexpected pending backup entry')
    for path in chain([work], work.rglob('*')):
        info = path.lstat()
        if (info.st_uid != os.getuid() or path.name == 'postmaster.pid'
                or stat.S_ISDIR(info.st_mode) and path.is_mount()
                or not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode) and info.st_nlink == 1)):
            raise RuntimeError('unsafe or active pending backup')
    for entry in entries:
        if entry.name == 'pointer.tmp':
            entry.unlink()
        else:
            shutil.rmtree(entry)
    return work
