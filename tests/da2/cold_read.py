"""Exercise the exact Unix peer boundary with synthetic credentials in private /run."""
import grp
import json
import os
from pathlib import Path
import pwd
import shutil
import socket
import subprocess
import sys


def probe(service, credential, pgdir):
    if any(os.readlink('/proc/self/ns/'+n) == os.readlink('/proc/1/ns/'+n) for n in ('net','mnt')):
        raise ValueError('requires private acceptance namespace')
    viewer = pwd.getpwnam('taiko-viewer')
    worker = pwd.getpwnam('taiko-worker')
    group = grp.getgrnam('taiko-db').gr_gid
    code = Path('/run/qa-bot')
    shutil.copytree(Path(os.environ['DA2_COLD_ROOT'])/'bot', code)
    subprocess.run(['chmod','-R','a+rX',code],check=True)
    pgdir.chmod(0o750)
    os.chown(pgdir,-1,group)
    os.chown(credential.parent,worker.pw_uid,worker.pw_gid)
    os.chown(credential,worker.pw_uid,worker.pw_gid)
    endpoint = '/run/taiko-da2-read.sock'
    with socket.socket(socket.AF_UNIX) as listener:
        listener.bind(endpoint)
        os.chown(endpoint,viewer.pw_uid,viewer.pw_gid)
        os.chmod(endpoint,0o600)
        listener.settimeout(8)
        listener.listen()
        request = json.dumps(dict(identity='12345',run=service['TAIKO_DA2_RUN_ID'],
                                  pin=service['TAIKO_DA2_SYSTEM_ID'],lifetime=15))
        with subprocess.Popen([sys.executable,'-IB','-c',"""
import socket,sys,json
with socket.socket(socket.AF_UNIX) as sock:
    sock.settimeout(12)
    sock.connect(sys.argv[1])
    sock.sendall(sys.argv[2].encode()+b'\\n')
    reader=sock.makefile()
    msg=json.loads(reader.readline())
    if msg['storage']!='postgres' or not msg['ready']: raise ValueError('unexpected storage')
    sock.sendall(b'{"method":"finish"}\\n')
    if not json.loads(reader.readline())['finished']: raise ValueError('lease open')
""", endpoint, request],user=viewer.pw_uid,group=viewer.pw_gid,extra_groups=[],
                              cwd='/',env={}) as client:
            with listener.accept()[0] as stream:
                paths = [str(code), '/opt/taiko-da2/current/lib/python3.11/site-packages',
                         '/opt/taiko-bot/current/lib/python3.11/site-packages']
                subprocess.run([sys.executable,'-B','-m','da2.ops.read_worker','--scope','taiko-full','--apply'],
                               stdin=stream,stdout=stream,cwd='/',user=worker.pw_uid,group=worker.pw_gid,
                               extra_groups=[group],env=dict(service,PYTHONPATH=':'.join(paths)),
                               timeout=17,check=True)
            if client.wait(timeout=4):
                raise RuntimeError('isolated viewer lease failed')
    print(json.dumps({'peer':'taiko-viewer','service':'taiko-worker','storage':'postgres'}),flush=True)
