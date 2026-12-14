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
    if (set(spec) != {'run','pin','identity','lifetime'} or spec['run'] != run or spec['pin'] != pin
            or not re.fullmatch('[A-Za-z0-9_-]{1,128}', spec['identity'])
            or type(spec['lifetime']) is not int or not 1 <= spec['lifetime'] <= 900):
        raise ValueError('unapproved read')
    return spec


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
    from taiko_store.bridge import main as bridge
    sys.argv = ['taiko_store.bridge','--root','/nonexistent/da2','--mode','read',
                '--identity',spec['identity'],'--lifetime',str(spec['lifetime'])]
    return bridge()


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception:
        sys.exit(2)
