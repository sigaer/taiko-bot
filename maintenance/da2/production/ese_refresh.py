"""Fetch public ESE assets as an unprivileged user. Install only chart/audio files."""
import base64
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
import tempfile

ESE = Path('/opt/taiko-da2/runtime/charts').resolve() / 'ese'
STATE = Path('/opt/taiko-da2/ese-published')
REPO = Path('/var/lib/taiko-da2-ese/git')
SOURCE = 'https://ese.tjadataba.se/ESE/ESE'
CATEGORIES = ('01 Pop', '02 Anime', '03 Vocaloid', '04 Children and Folk',
              '05 Variety', '06 Classical', '07 Game Music', '09 Namco Original')


def asset(name):
    path = PurePosixPath(name)
    if (len(path.parts) < 2 or path.parts[0] not in CATEGORIES or '..' in path.parts or
            path.suffix.lower() not in ('.ogg', '.tja') or name != str(path)):
        raise ValueError('invalid ESE asset')
    target = ESE / path
    if target.resolve() != target:
        raise ValueError('unexpected link in ESE assets')
    return target


def git(*args, data=None):
    cmd = ['git', '-c', 'credential.helper=', '-c', 'credential.interactive=false', '-C', REPO, *args]
    if args[0] not in ('fetch', '-c', 'lfs'):
        return subprocess.run(cmd, input=data, check=True, stdout=subprocess.PIPE).stdout
    try:
        return subprocess.run(['timeout', '120', *cmd], input=data, check=True, stdout=subprocess.PIPE).stdout
    except subprocess.CalledProcessError:
        proxy = os.environ.get('MIHOMO_PROXY')
        if not proxy:
            raise
        env = dict(os.environ, http_proxy=proxy, https_proxy=proxy, HTTP_PROXY=proxy, HTTPS_PROXY=proxy)
        return subprocess.run(['timeout', '120', *cmd], input=data, env=env, check=True, stdout=subprocess.PIPE).stdout


def tree(revision):
    entries = {}
    for row in git('ls-tree', '-r', '-z', revision, '--', *CATEGORIES).split(b'\0'):
        if not row:
            continue
        attr, path = row.decode().split('\t', 1)
        mode, kind, oid = attr.split()
        if kind == 'blob' and mode in ('100644', '100755') and path.lower().endswith(('.tja', '.ogg')):
            entries[path] = oid
    return entries


def fetch():
    REPO.mkdir(exist_ok=True)
    if not (REPO / 'HEAD').exists():
        git('init', '--bare', '-b', 'master')
    git('config', 'remote.origin.url', SOURCE)
    git('config', 'remote.origin.promisor', 'true')
    git('config', 'remote.origin.partialclonefilter', 'blob:none')
    git('fetch', '--depth=1', '--no-tags', '--filter=blob:none', 'origin', '+refs/heads/master:refs/heads/master')
    revision = git('rev-parse', 'HEAD').decode().strip()
    previous = (STATE / 'revision').read_text().strip() if (STATE / 'revision').exists() else ''
    before = tree(previous) if previous else {}
    after = tree(revision)
    if not after:
        raise RuntimeError('missing ESE tree')
    changes = []
    for name, oid in after.items():
        target = asset(name)
        if not target.exists():
            changes.append((name, oid, ''))
        elif name in before and before[name] != oid:
            changes.append((name, oid, before[name]))
    if changes:
        wants = sorted({v for _, x, y in changes for v in (x, y) if v})
        git('-c', 'fetch.negotiationAlgorithm=noop', 'fetch', '--no-write-fetch-head', '--no-tags', '--filter=blob:none', 'origin', '--stdin',
            data=('\n'.join(wants) + '\n').encode())
    def data(oid):
        content = git('cat-file', 'blob', oid)
        if content.startswith(b'version https://git-lfs.github.com/spec/v1'):
            content = git('lfs', 'smudge', data=content)
        return base64.b64encode(content).decode()

    def get(change):
        name, oid, old = change
        return json.dumps([name, data(oid), data(old) if old else ''])

    with ThreadPoolExecutor(max_workers=4) as pool:
        for line in pool.map(get, changes):
            print(line)
    print(json.dumps([revision]))


def install():
    retained = 0
    installed = 0
    template = next(ESE.rglob('*.tja'))

    def apply_access(path, model):
        os.chown(path, 0, model.stat().st_gid)
        os.chmod(path, model.stat().st_mode & 0o777)
        acl = 'system.posix_acl_access'
        if acl in os.listxattr(model):
            os.setxattr(path, acl, os.getxattr(model, acl))

    for line in sys.stdin:
        row = json.loads(line)
        if len(row) == 1 and re.fullmatch('[a-f0-9]{40}', row[0]):
            (STATE / 'incoming').write_text(row[0] + '\n')
            os.replace(STATE / 'incoming', STATE / 'revision')
            print('ESE revision', row[0], 'installed', installed, 'retained local', retained)
            return
        name, payload, expected = row
        target = asset(name)
        body = base64.b64decode(payload, validate=True)
        if not body or body.startswith(b'version https://git-lfs.github.com/spec/v1'):
            raise ValueError('missing ESE content')
        if target.exists():
            if not expected or target.read_bytes() != base64.b64decode(expected, validate=True):
                retained += 1
                continue
            prior = STATE / 'retained' / (STATE / 'revision').read_text().strip() / name
            prior.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            if not prior.exists():
                with tempfile.NamedTemporaryFile(dir=prior.parent, delete=False) as history:
                    shutil.copyfile(target, history.name)
                os.replace(history.name, prior)
        parent = ESE
        for part in PurePosixPath(name).parts[:-1]:
            parent /= part
            if not parent.exists():
                parent.mkdir(mode=0o750)
                apply_access(parent, ESE)
        with tempfile.NamedTemporaryFile(dir=parent, delete=False) as temporary:
            temporary.write(body)
        apply_access(temporary.name, template)
        os.replace(temporary.name, target)
        installed += 1
    raise RuntimeError('incomplete ESE asset stream')


if __name__ == '__main__':
    {'fetch': fetch, 'install': install}[sys.argv[1]]()
