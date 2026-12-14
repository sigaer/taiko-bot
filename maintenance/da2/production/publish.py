"""Publish verified installed PG services. Never open the old global edge marker."""
import json
from pathlib import Path
import shutil
import subprocess as sp
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from live_edge import BASE, SITES, NGINX, CONF, run

HERE = Path(__file__).resolve().parent
ROOT = Path('/opt/taiko-da2/final-1214')
PATCH = ROOT.parent / 'viewer-1.28.4-pg'
PATCH_HASH = '6466c12a27a37b17673dd1377c32fb80714887de745362bdbf19a67752a93e72'
EDGE = HERE.parent / 'edge'
SOCKET = '/run/taiko-da2-www.sock'
HOST = 'viewer.sakura-bot.cn'
BOT = '11b3a44f214ee79d44366fd2929dbfeb529762247be8f7f1316a8dbbdf04b52d'
VIEWER = '636eda4787facf610c108bbe2d1b91ed94a51a61bb7c6e46c24f28e2c14f4c3b'


def verify(base, names, digest):
    cmd = ['bash', '-euo', 'pipefail', '-c',
           'find "$@" -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum | sha256sum', 'verify', *names]
    if sp.check_output(cmd, cwd=base).decode().split()[0] != digest:
        raise RuntimeError('Unverified artifact')


def render(key, original):
    _, host, count = SITES[key]
    line = 'server_name ' + host + ';'
    if original.count(line) != count:
        raise RuntimeError('Vhost changed')
    if key in ('upload','sakura'):
        return original.replace(line, line + '\n' + (EDGE / (key+'.inc')).read_text())
    if key == 'forum':
        return original
    rules = r"""
    # DA2 Viewer PG ingress
    if ($uri ~* ^/api/(?:taiko/)?internal(?:/|$)) { return 403; }
    if ($uri ~* ^/api/account/(?:manual|songs/(?:create|update|import|delete))(?:/|$)) { return 403; }
    if ($uri ~* ^/taiko-api/guide/) { return 403; }
    """
    return (original.replace(line, line + rules)
            .replace('http://127.0.0.1:3100;', 'http://unix:' + SOCKET + ':;')
            .replace('/home/sigaer/taiko/taiko-forum/taiko_viewer/.output/public/', str(ROOT)+'/public/'))


def switch():
    viewer = BASE / SITES['viewer'][0]
    if SOCKET in viewer.read_text():
        if any('taiko_da2_closed' in (BASE/SITES[k][0]).read_text() for k in ('viewer','forum')):
            raise RuntimeError('Unexpected maintenance rule')
        if any('taiko_da2_closed' not in (BASE/SITES[k][0]).read_text() for k in ('upload','sakura')):
            raise RuntimeError('Missing legacy edge guard')
        run(NGINX, '-t', '-c', CONF)
        return
    prior = Path(tempfile.mkdtemp(prefix='da2-nginx-',dir='/root'))
    run(NGINX,'-t','-c',CONF)
    changed = []
    try:
        for key,(name,host,_) in SITES.items():
            path = BASE/name
            txt = path.read_text()
            line = 'server_name ' + host + ';'
            snippet = line+'\n'+(EDGE/(key+'.inc')).read_text()
            if txt.count(snippet) != SITES[key][2]:
                raise RuntimeError('Unexpected config drift')
            updated = render(key, txt.replace(snippet,line))
            if updated == txt:
                continue
            shutil.copy2(path, prior/name)
            changed.append(path)
            temp = path.with_suffix('.da2-new')
            shutil.copy2(path, temp)
            temp.write_text(updated)
            temp.replace(path)
        run(NGINX,'-t','-c',CONF)
        run(NGINX,'-c',CONF,'-s','reload')
    except BaseException:
        for path in reversed(changed):
            if (prior/path.name).exists():
                shutil.copy2(prior/path.name,path)
        raise
    print('Original vhosts saved in', prior)


def deploy_patch():
    import time
    verify(PATCH, ['./server','./public'], PATCH_HASH)
    path = Path('/etc/systemd/system/taiko-da2@viewer.service.d/viewer-pg.conf')
    if path.exists() and path.read_bytes() == (HERE/path.name).read_bytes():
        return
    if path.exists():
        raise RuntimeError('Unrecognized drop-in')
    run('install','-m644',str(HERE/path.name),str(path))
    try:
        run('systemctl','daemon-reload')
        run('systemctl','restart','taiko-da2@viewer')
        run('systemctl','start','taiko-da2-internal.target')
        for _ in range(40):
            time.sleep(0.25)
            if sp.call(['curl','--noproxy','*','--unix-socket',SOCKET,'--max-time','3','-fs','-o','/dev/null','http://'+HOST+'/api/account/auth/me'])==0:
                break
        else:
            raise RuntimeError('Viewer unavailable')
        data=sp.check_output(['curl','--noproxy','*','--unix-socket',SOCKET,'--max-time','25','-fsS',
                              'http://'+HOST+'/api/content/random-v2-constants?songId=1541&difficulty=oni'])
        result=json.loads(data)
        if result.get('mapping')!='song_id+difficulty' or result['coverage']['eligible']<6100 or result['total']!=1:
            raise RuntimeError('Invalid simulation mapping')
        print('Chart coverage',result['coverage'],result['dataQuality'])
    except BaseException:
        path.unlink()
        run('systemctl','daemon-reload')
        run('systemctl','restart','taiko-da2@viewer')
        run('systemctl','start','taiko-da2-internal.target')
        raise


def bot_runtime():
    # -I subprocesses do not inherit sys.path from the parent launcher.
    env = ROOT.parent / 'bot-env'
    if not (env/'bin/python').exists():
        run('/usr/bin/python3','-I','-m','venv','--without-pip',str(env))
    site = env/'lib/python3.11/site-packages'
    (site/'taiko.pth').write_text(
        f'{ROOT}/lib\n{ROOT}/bot\n{ROOT}/ops\n'
        '/opt/taiko-da2/current/lib/python3.11/site-packages\n'
        'import sys,legacy_guard; sys.addaudithook(legacy_guard.guard)\n')
    run(str(env/'bin/python'),'-IB','-c','import dotenv, psycopg2, numpy, legacy_guard')
    target = 'taiko-da2-internal.target'
    run('install','-m644',str(HERE/target),'/etc/systemd/system/')
    run('systemctl','daemon-reload')


def main():
    if Path('/run/taiko-da2-edge.open').exists() or not all(
        Path('/etc/taiko-da2', name).is_file() for name in ('accepted-run.env','internal.env','maintenance')):
        raise RuntimeError('PG scope missing')
    run('systemctl','start','taiko-da2-internal.target')
    for name in ('pg.service','@bot','@viewer','@worker','@sync','@timer','read.socket','compute.socket'):
        run('systemctl','is-active','taiko-da2'+('' if name.startswith('@') else '-')+name)
    if sys.argv[1:] == ['bot','0.47.1']:
        verify(ROOT/'bot', ['.'], BOT)
        bot_runtime()
        path=Path('/etc/systemd/system/taiko-da2@bot.service.d/bot-business.conf')
        if not path.exists() or path.read_bytes()!=(HERE/path.name).read_bytes():
            run('install','-m644',str(HERE/path.name),str(path))
            run('systemctl','daemon-reload')
            run('systemctl','restart','taiko-da2@bot.service')
            run('systemctl','start','taiko-da2-internal.target')
        for task in ('catalog','practice'):
            for ext in ('timer','service'):
                run('install','-m644',str(HERE/f'taiko-da2-{task}.{ext}'),'/etc/systemd/system/')
        run('systemctl','daemon-reload')
        run('systemctl','enable','--now','taiko-da2-practice.timer','taiko-da2-catalog.timer')
        run('systemctl','is-active','taiko-da2@bot')
        print('Bot 0.47.1 PG active')
        return
    if sys.argv[1:] != ['viewer','1.28.4'] or json.loads((ROOT/'server/package.json').read_text())['version'] != '1.28.4':
        raise RuntimeError('Unknown release')
    verify(ROOT, ['./server','./public'], VIEWER)
    for ext in ('socket','service'):
        run('install','-m644',str(HERE/('taiko-da2-www.'+ext)),'/etc/systemd/system/')
    run('systemctl','daemon-reload')
    run('systemctl','enable','--now','taiko-da2-www.socket')
    run('curl','--noproxy','*','--unix-socket',SOCKET,'--max-time','10','-fsS','-o','/dev/null','http://'+HOST+'/api/forum/home')
    deploy_patch()
    switch()
    for file in HERE.glob('taiko-da2-https.*'):
        run('install','-m644',str(file),'/etc/systemd/system/')
    run('systemctl','daemon-reload')
    run('systemctl','enable','--now','taiko-da2-https.timer')
    for uri in ('/', '/api/forum/home'):
        result=sp.check_output(['curl','--noproxy','*','--max-time','15','-fsS','-o','/dev/null',
                                '-w','%{http_code} %{remote_ip} %{ssl_verify_result}','https://'+HOST+uri],text=True)
        code,ip,tls=result.split()
        if (code,tls)!=('200','0'):
            raise RuntimeError('Public HTTPS unavailable')
        print(HOST+uri,code,ip,'tls',tls)


if __name__ == '__main__':
    main()
