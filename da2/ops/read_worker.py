"""Serve one read-only Publication lease from an authenticated systemd socket."""
import argparse
import json
import os
import pwd
import re
import signal
import socket
import struct
import sys

from .production import settings


def request(stream, run, pin):
    raw = stream.readline(513)
    if len(raw) > 512 or not raw.endswith(b'\n'):
        raise ValueError('invalid frame')
    spec = json.loads(raw)
    if set(spec) == {'run', 'pin', 'kind', 'args'} and spec['kind'] == 'current':
        fields = spec['args']
        if (spec['run'] != run or spec['pin'] != pin or not isinstance(fields, list)
                or len(fields) not in (2, 3) or not all(isinstance(v, str) for v in fields)
                or not re.fullmatch('[A-Za-z0-9_-]{1,128}', fields[0])
                or fields[1] not in ('title', 'songs')
                or (len(fields) == 3 and (fields[1] != 'songs' or not re.fullmatch('[1-9][0-9]{0,14}', fields[2])))):
            raise ValueError('invalid current selection')
        return spec
    if (set(spec) != {'run','pin','identity','lifetime'} or spec['run'] != run or spec['pin'] != pin
            or not re.fullmatch('[A-Za-z0-9_-]{1,128}', spec['identity'])
            or type(spec['lifetime']) is not int or not 1 <= spec['lifetime'] <= 900):
        raise ValueError('unapproved read')
    return spec


def current(fields):
    from da2 import catalog, runtime
    from da2.score_repo import ScoreRepository

    title = fields[1] == 'title'
    aliases = None if title else catalog.aliases()
    with runtime.session('score', readonly=True) as cur:
        return ScoreRepository.current_for_profile(
            cur, runtime.run_id(), fields[0], title_only=title,
            song_no=int(fields[2]) if len(fields) == 3 else None, aliases=aliases)


def main():
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument('--scope', required=True, choices=['taiko-full'])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--dry-run', action='store_true')
    mode.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    if args.dry_run:
        print('one taiko-viewer socket, taiko-worker role, shared lease only')
        return 0
    signal.alarm(10)
    service, run, _, pin = settings()
    if service != 'worker' or not pin or os.geteuid() != pwd.getpwnam('taiko-worker').pw_uid:
        raise ValueError('service identity')
    with socket.socket(fileno=os.dup(0)) as sock:
        if sock.family != socket.AF_UNIX or sock.getsockname() != '/run/taiko-da2-read.sock':
            raise ValueError('unexpected socket')
        _, uid, _ = struct.unpack('3i',sock.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))
        if uid != pwd.getpwnam('taiko-viewer').pw_uid:
            raise ValueError('peer identity')
    spec = request(sys.stdin.buffer,run,pin)
    if spec.get('kind') == 'current':
        signal.alarm(120)
        body = json.dumps(current(spec['args']), allow_nan=False, separators=(',', ':')).encode()
        if len(body) > 30 * 1024**2:
            raise ValueError('invalid response size')
        sys.stdout.buffer.write(len(body).to_bytes(4, 'big') + body)
        return 0
    from taiko_store.bridge import main as bridge
    sys.argv = ['taiko_store.bridge','--root','/nonexistent/da2','--mode','read',
                '--identity',spec['identity'],'--lifetime',str(spec['lifetime'])]
    return bridge()


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception:
        sys.exit(2)
