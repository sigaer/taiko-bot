"""Read-only preflight for Makina's optional ESE bind mount. Run outside the unit."""
from collections import Counter
from hashlib import file_digest
from pathlib import Path
import os
import sys

LEGACY = Path('/home/sigaer/git/ESE_autosync')
PUBLISHED = Path('/opt/taiko-da2/runtime/charts/ese')
REVISION = Path('/opt/taiko-da2/ese-published/revision')


def assets(root, *, legacy):
    def fail(error):
        raise error

    found = {}
    for parent, dirs, names in os.walk(root, onerror=fail):
        base = Path(parent)
        if legacy and base == root and '.git' in dirs:
            dirs.remove('.git')
        for name in dirs + names:
            path = base / name
            if path.is_symlink() or name == '.git':
                raise ValueError(f'unexpected link or Git path {path}')
        for name in names:
            path = base / name
            if not path.is_file():
                raise ValueError(f'not a regular file {path}')
            if path.suffix.lower() in ('.tja', '.ogg', '.opus', '.wav', '.mp3'):
                found[path.relative_to(root)] = path
            elif not legacy:
                raise ValueError(f'unexpected file under published ESE {path}')
    return found


def digest(path):
    with path.open('rb') as asset:
        if not path.stat().st_size or asset.peek(64).startswith(b'version https://git-lfs.github.com/spec/v1'):
            raise ValueError(f'empty file or LFS pointer {path}')
        return file_digest(asset, 'sha256').digest()


def check(old, live, revision):
    before = revision.stat()
    if old.is_symlink() or old.samefile(live) or not before.st_size:
        raise ValueError('need distinct roots outside the service and a published revision')
    previous, current = assets(old, legacy=True), assets(live, legacy=False)
    if not any(name.suffix.lower() == '.tja' for name in previous):
        raise ValueError('no legacy ESE charts found')
    counts = Counter()
    for name, source in previous.items():
        if name not in current:
            raise ValueError(f'missing relative path {name}')
        if digest(source) != digest(current[name]):
            raise ValueError(f'content mismatch {name}')
        counts[name.suffix.lower()] += 1
    for name in current.keys() - previous.keys():
        digest(current[name])
        counts['new'] += 1
    after = revision.stat()
    if not os.path.samestat(before, after) or before.st_mtime_ns != after.st_mtime_ns:
        raise ValueError('ESE publication changed during preflight')
    return counts


if __name__ == '__main__':
    try:
        print(dict(check(LEGACY, PUBLISHED, REVISION)))
    except (OSError, ValueError) as exc:
        sys.exit(f'ESE preflight failed: {exc}')
