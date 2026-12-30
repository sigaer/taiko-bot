"""Single-host, one verified base plus subsequent WAL. Never touch a live PGDATA file."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import pwd
import re
import shutil
import subprocess
import tarfile
import tempfile
import time
from uuid import uuid4

from .backup_workspace import PENDING, prepare_workspace
from .production import SOCKET, PORT
from .restore_probe import (
    BIN, SPOOL, archive_point, business_digest, check, connect, restore, schema, verify_segment,
)
from .watch import DATA

ROOT = Path('/var/lib/taiko-da2-backup')
GIB = 1 << 30
BASE_LIMIT = 8 * GIB
ROTATE_WAL = 3 * GIB
MAX_AGE = 86400
FLOOR = 5 * GIB
FILES = ('backup_manifest', 'base.tar.gz', 'pg_wal.tar.gz')
CURRENT = ROOT / 'current.json'


def sha(path):
    with path.open('rb') as fp:
        return hashlib.file_digest(fp, 'sha256').hexdigest()


def sync(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def stored(expected):
    if not CURRENT.exists():
        check(not CURRENT.is_symlink())
        return None
    check(CURRENT.resolve() == CURRENT)
    info = json.loads(CURRENT.read_bytes())
    check(info['cluster'] == expected and re.fullmatch('base-[a-f0-9]{32}', info['directory']))
    directory = ROOT / info['directory']
    check(directory.resolve(strict=True) == directory and directory.is_dir())
    check(set(p.name for p in directory.iterdir()) == set(FILES))
    for name in FILES:
        check((directory/name).is_file() and not (directory/name).is_symlink())
    return info


def prune(old, new):
    # A successful named-point replay from the successor is required before retirement.
    check(stored(new['cluster']) == new)
    if old:
        prior = ROOT / old['directory']
        check(prior != ROOT / new['directory'])
        for name in FILES:
            check(old['sha256'][name] == sha(prior/name))
        print('retire', json.dumps(old, sort_keys=True), flush=True)
        for name in FILES:
            (prior/name).unlink()
        prior.rmdir()
    for file in sorted(SPOOL.iterdir()):
        if not re.fullmatch('[A-F0-9]{24}(?:[.][A-F0-9]{8}[.]backup)?[.]gz', file.name):
            continue
        if file.name[:8] != new['first'][:8] or file.name[:24] >= new['first']:
            continue
        check(file.resolve() == file and file.is_file() and file.stat().st_uid == os.getuid())
        print('expired WAL', file, file.stat().st_size, sha(file), flush=True)
        file.unlink()
    sync(SPOOL)
    sync(ROOT)


def replay(base, expected, digest, marker, *, business=None):
    root = Path(tempfile.mkdtemp(dir=ROOT / PENDING, prefix='verify-'))
    data = root / 'db'
    data.mkdir(mode=0o700)
    manifest = json.loads((base/'backup_manifest').read_bytes())
    check(manifest['WAL-Ranges'] and len(manifest['WAL-Ranges']) == 1)
    span = manifest['WAL-Ranges'][0]
    hi, lo = [int(k, 16) for k in span['Start-LSN'].split('/')]
    first = '%08X%08X%08X' % (span['Timeline'], hi, lo >> 24)
    verify_segment(SPOOL / (first + '.gz'))
    for name, target in [('base.tar.gz', data), ('pg_wal.tar.gz', data/'pg_wal')]:
        with tarfile.open(base/name, 'r:gz') as tf:
            for member in tf:
                check(member.isfile() or member.isdir())
                dest = (target / member.name).resolve()
                check(dest.is_relative_to(target) and not member.name.startswith('/'))
                if member.isdir():
                    dest.mkdir(mode=0o700, parents=True, exist_ok=True)
                else:
                    check(shutil.disk_usage(ROOT).free > FLOOR + member.size)
                    dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                    with tf.extractfile(member) as source, dest.open('xb') as out:
                        shutil.copyfileobj(source, out, 1 << 20)
    shutil.copyfile(base/'backup_manifest', data/'backup_manifest')
    subprocess.run([BIN/'pg_verifybackup', data], check=True, timeout=1800)
    restore(root, expected, digest, marker, business=business)
    check(not (data/'postmaster.pid').exists() and root.resolve() == root and root.parent == ROOT / PENDING)
    check(not any(p.is_mount() or p.is_symlink() for p in root.rglob('*')))
    checksum = hashlib.sha256()
    for path in sorted(root.rglob('*')):
        if path.is_file():
            checksum.update(str(path.relative_to(root)).encode()+b'\0'+bytes.fromhex(sha(path)))
    print('verified restore', root, int(subprocess.check_output(['du','-sB1',root]).split()[0]),
          checksum.hexdigest(), marker, flush=True)
    shutil.rmtree(root)
    return first


def create(conn, expected, digest, old):
    base = ROOT / PENDING / ('base-' + uuid4().hex)
    base.mkdir(mode=0o700)
    print('create', base, flush=True)
    args = [BIN/'pg_basebackup', '-w', '-h', SOCKET, '-p', str(PORT), '-U', 'taiko_db_admin',
            '-D', base, '-X', 'stream', '-Ft', '-Z', 'gzip:1', '--manifest-checksums=SHA256', '--checkpoint=fast']
    with subprocess.Popen(args) as process:
        try:
            while process.poll() is None:
                check(sum(p.stat().st_size for p in base.iterdir()) < BASE_LIMIT)
                check(shutil.disk_usage(ROOT).free > FLOOR)
                time.sleep(0.25)
        except BaseException:
            process.terminate()
            raise
        check(process.returncode == 0)
    check(set(p.name for p in base.iterdir()) == set(FILES))
    size = sum(p.stat().st_size for p in base.iterdir())
    check(size <= BASE_LIMIT)
    marker = 'taiko_' + uuid4().hex
    segment = archive_point(conn, marker)
    first = replay(base, expected, digest, marker)
    info = dict(cluster=expected, directory=base.name, bytes=size, verified=int(time.time()),
                first=first, last=segment, recovery_point=marker, schema=digest,
                sha256={name:sha(base/name) for name in FILES})
    sync(base)
    # Do the fallible file writes before moving the verified candidate into place.
    with (base.parent / 'pointer.tmp').open('xb') as tmp:
        tmp.write(json.dumps(info, sort_keys=True).encode())
        tmp.flush()
        os.fsync(tmp.fileno())
    base.rename(ROOT / base.name)
    sync(ROOT)
    os.replace(tmp.name, CURRENT)
    sync(ROOT)
    print('verified base', json.dumps(info, sort_keys=True), flush=True)
    prune(old, info)


def main():
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument('--scope', required=True, choices=['taiko-full'])
    parser.add_argument('--system-id', required=True)
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--rotate', action='store_true', help='verify and replace even if not due')
    action.add_argument('--verify', action='store_true', help='replay the retained base through the current WAL')
    parser.add_argument('--compare-runtime', action='store_true', help='closed maintenance only, compare runtime tables')
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--apply', action='store_true')
    mode.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    if args.compare_runtime:
        check(args.verify and Path('/etc/taiko-da2/maintenance').is_file())
    os.umask(0o077)
    check(os.getuid() == pwd.getpwnam('taiko-pg').pw_uid)
    check(not any(k.startswith(('PG','DA2_TEST_', 'TAIKO_DB_')) for k in os.environ))
    for root in (ROOT, SPOOL):
        check(root.resolve(strict=True) == root and root.stat().st_uid == os.getuid()
              and not root.stat().st_mode & 0o077)
    lock = os.open(ROOT, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        old = stored(args.system_id)
        allowed = {PENDING}
        if old:
            allowed.update((old['directory'], CURRENT.name))
        check(all(p.name in allowed for p in ROOT.iterdir()))
        size = sum(p.stat().st_size for p in SPOOL.iterdir())
        due = args.rotate or not old or time.time()-old['verified'] >= MAX_AGE or size >= ROTATE_WAL
        with connect(SOCKET, PORT) as conn:
            with conn, conn.cursor() as cur:
                cur.execute("""SELECT system_identifier::text,current_setting('data_directory'),
                   current_setting('cluster_name'),pg_is_in_recovery(),current_setting('archive_mode'),
                   pg_size_bytes(current_setting('wal_segment_size')),
                   (SELECT count(*) FROM pg_tablespace WHERE spcname NOT IN ('pg_default','pg_global'))
                   FROM pg_control_system()""")
                check(cur.fetchone() == (args.system_id, DATA, 'taiko-da2', False, 'on', 2**24, 0))
                digest = schema(cur)
                business = business_digest(cur) if args.compare_runtime else None
            print('single host', 'verify' if args.verify else 'rotate' if due else 'current',
                  'wal_bytes', size, flush=True)
            if args.apply and (due or args.verify):
                check([l.split(':')[0].strip() for l in Path('/proc/net/dev').read_text().splitlines()[2:]] == ['lo'])
                prepare_workspace(ROOT)
                if args.verify:
                    check(old is not None)
                    base = ROOT / old['directory']
                    check(all(sha(base/name) == old['sha256'][name] for name in FILES))
                    marker = 'taiko_' + uuid4().hex
                    archive_point(conn, marker)
                    check(replay(base, args.system_id, digest, marker, business=business) == old['first'])
                else:
                    create(conn, args.system_id, digest, old)

    finally:
        os.close(lock)


if __name__ == '__main__':
    main()
