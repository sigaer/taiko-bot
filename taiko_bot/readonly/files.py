"""Stable, descriptor-relative reads under operator-selected Linux directories."""
from contextlib import ExitStack, contextmanager
from hashlib import sha256
import os
from pathlib import Path
import stat


def digest(data):
    return sha256(data).hexdigest()


def signature(st):
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns


@contextmanager
def directory_fd(root):
    root = Path(root).absolute()
    flags = os.O_DIRECTORY | os.O_NOFOLLOW
    with ExitStack() as stack:
        fd = os.open('/', flags)
        stack.callback(os.close, fd)
        for part in root.parts[1:]:
            if part == '..':
                raise ValueError('invalid root')
            fd = os.open(part, flags, dir_fd=fd)
            stack.callback(os.close, fd)
        yield fd


@contextmanager
def registered_stream(root, relative):
    parts = relative.split('/')
    if any(p in ('', '.', '..') or '\x00' in p for p in parts):
        raise ValueError('invalid registered asset name')
    with directory_fd(root) as parent, ExitStack() as stack:
        for part in parts[:-1]:
            parent = os.open(part, os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
            stack.callback(os.close, parent)
        fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
        with os.fdopen(fd, 'rb') as stream:
            before = os.fstat(fd)
            if not stat.S_ISREG(before.st_mode):
                raise ValueError('not a regular file')
            yield stream, before
            # Re-open the parent from the configured root: an ancestor may have
            # been atomically replaced while the old directory FD remained valid.
            with directory_fd(Path(root).joinpath(*parts[:-1])) as current_parent:
                after = os.stat(parts[-1], dir_fd=current_parent, follow_symlinks=False)
            if signature(before) != signature(after) or signature(before) != signature(os.fstat(fd)):
                raise ValueError('unstable file')


def read_registered(root: Path, relative: str, limit: int):
    with registered_stream(root, relative) as (stream, before):
        if before.st_size > limit:
            raise ValueError('unsupported file size')
        data = stream.read(before.st_size + 1)
        if len(data) != before.st_size:
            raise ValueError('unstable file')
    return data


def catalog_bytes(path):
    data = read_registered(path.parent, path.name, 16 << 20)
    return data, digest(data)


def catalog_signature(path):
    st = path.lstat()
    if not stat.S_ISREG(st.st_mode):
        raise ValueError('invalid catalog file')
    return signature(st)
