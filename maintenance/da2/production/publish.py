"""Publish verified installed PG services. Never open the old global edge marker."""
from email.parser import BytesHeaderParser
import json
from hashlib import sha256
import os
from pathlib import Path
import re
import shutil
import subprocess as sp
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bot_transition import recheck_first_launch, verify_transition
from live_edge import BASE, SITES, NGINX, CONF, run

HERE = Path(__file__).resolve().parent
ROOT = Path('/opt/taiko-da2/runtime')
RELEASE = json.loads((HERE / 'release.json').read_text())


def artifact(name):
    version, digest = RELEASE[name]['version'], RELEASE[name]['sha256']
    if not re.fullmatch(r'[0-9]+[.][0-9]+[.][0-9]+', version) or not re.fullmatch('[0-9a-f]{64}', digest):
        raise ValueError('Invalid release version or checksum')
    prefix = f'{name}-{version}-' + ('pg-' if name == 'viewer' else '')
    return version, ROOT.parent / (prefix + digest[:10]), digest


BOT_VERSION, PACKAGE, BOT_HASH = artifact('bot')
VIEWER_VERSION, PATCH, PATCH_HASH = artifact('viewer')
EDGE = HERE.parent / 'edge'
SOCKET = '/run/taiko-da2-www.sock'
HOST = 'viewer.sakura-bot.cn'


def unit_bytes(name):
    return ((HERE / name).read_text().replace('@PACKAGE@', str(PACKAGE / 'bot'))
            .replace('@VIEWER@', str(PATCH))).encode()


def install_unit(name, path):
    data = unit_bytes(name)
    if path.exists() and path.read_bytes() == data:
        return False
    temp = path.with_suffix('.da2-new')
    temp.write_bytes(data)
    temp.chmod(0o644)
    temp.replace(path)
    return True


def verify(base, names, digest):
    cmd = ['bash', '-euo', 'pipefail', '-c',
           'find "$@" -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum | sha256sum', 'verify', *names]
    if sp.check_output(cmd, cwd=base).decode().split()[0] != digest:
        raise RuntimeError('Unverified artifact')


def verify_runtime():
    verify(ROOT, ['./node', './guard.mjs', './launch.py'], RELEASE['runtime'])


def verify_bot():
    bot = PACKAGE / 'bot'
    verify_transition(bot, BOT_VERSION, BOT_HASH)
    verify(bot, ['.'], BOT_HASH)
    info = bot / f'taiko_bot-{BOT_VERSION}.dist-info'
    if list(bot.glob('taiko_bot-*.dist-info')) != [info]:
        raise RuntimeError('Bot distribution version disagrees with release manifest')
    with (info / 'METADATA').open('rb') as stream:
        if BytesHeaderParser().parse(stream).get_all('Version') != [BOT_VERSION]:
            raise RuntimeError('Bot metadata version disagrees with release manifest')


def public_api_ready():
    return (Path('/run/taiko-da2-public-score.sock').is_socket()
            and sp.run(['systemctl','is-active','--quiet','taiko-da2-public.service']).returncode == 0)


def strip_retired_rules(original):
    retired = {
        'if ($uri ~* ^/api/account/(?:manual|songs/(?:create|update|import|delete))(?:/|$)) { return 403; }',
        'if ($uri ~* ^/taiko-api/guide/) { return 403; }',
    }
    return ''.join(row for row in original.splitlines(keepends=True) if row.strip() not in retired)


def render(key, original):
    _, host, count = SITES[key]
    line = 'server_name ' + host + ';'
    if original.count(line) != count:
        raise RuntimeError('Vhost changed')
    if key == 'upload' and Path('/run/taiko-da2-login.sock').is_socket():
        return original
    if key == 'sakura' and public_api_ready():
        return original
    if key in ('upload','sakura'):
        return original.replace(line, line + '\n' + (EDGE / (key+'.inc')).read_text())
    if key == 'forum':
        return original
    # Keep the internal boundary even on a site that was switched previously.
    guard = 'if ($uri ~* ^/api/(?:taiko/)?internal(?:/|$)) { return 403; }'
    if guard not in original:
        original = original.replace(line, line + '\n    # DA2 Viewer PG ingress\n    ' + guard)
    text = strip_retired_rules(original)
    text = text.replace('http://127.0.0.1:3100;', 'http://unix:' + SOCKET + ':;')
    text = text.replace('/home/sigaer/taiko/taiko-forum/taiko_viewer/.output/public/', str(PATCH)+'/public/')
    return re.sub(r'/opt/taiko-da2/(?:final-1214|viewer-[0-9.]+-pg(?:-[a-f0-9]{10})?)/public/',
                  str(PATCH)+'/public/', text)


def switch():
    connected = SOCKET in (BASE / SITES['viewer'][0]).read_text()
    if connected:
        if any('taiko_da2_closed' in (BASE/SITES[k][0]).read_text() for k in ('viewer','forum')):
            raise RuntimeError('Unexpected maintenance rule')
        if not public_api_ready() and 'taiko_da2_closed' not in (BASE/SITES['sakura'][0]).read_text():
            raise RuntimeError('Missing legacy edge guard')
    changed = {}
    for key in (('viewer',) if connected else SITES):
        name, host, count = SITES[key]
        path = BASE / name
        text = path.read_text()
        before = text
        if not connected:
            line = 'server_name ' + host + ';'
            snippet = line+'\n'+(EDGE/(key+'.inc')).read_text()
            if text.count(snippet) != count:
                raise RuntimeError('Unexpected config drift')
            text = text.replace(snippet, line)
        updated = render(key, text)
        if updated != before:
            changed[path] = updated
    run(NGINX, '-t', '-c', CONF)
    if not changed:
        return
    # Retain only the directly preceding config for each site, outside nginx includes.
    prior = Path('/var/lib/taiko-maintenance/previous-vhosts')
    prior.mkdir(mode=0o700, parents=True, exist_ok=True)
    saved = []
    try:
        for path, body in changed.items():
            shutil.copy2(path, prior/path.name)
            temp = path.with_suffix('.da2-new')
            shutil.copy2(path, temp)
            temp.write_text(body)
            temp.replace(path)
            saved.append(path)
        run(NGINX,'-t','-c',CONF)
        run(NGINX,'-c',CONF,'-s','reload')
    except BaseException:
        for path in reversed(saved):
            shutil.copy2(prior/path.name, path)
        raise


def prepare_plot_fonts(directory):
    # Materialize only Matplotlib's system font index. Compute processes keep
    # writing exclusively to their own PrivateTmp and never share user images.
    data = sp.check_output(['runuser', '-u', 'taiko-worker', '--',
        str(ROOT.parent / 'current/bin/python'), '-IBc', """
import os, pathlib, sys, tempfile
sys.path.insert(0, sys.argv[1])
with tempfile.TemporaryDirectory() as scratch:
    os.environ['MPLCONFIGDIR'] = scratch
    from matplotlib import font_manager
    index, = pathlib.Path(scratch).glob('fontlist-v*.json')
    sys.stdout.buffer.write(index.name.encode() + b'\\n' + index.read_bytes())
""", str(ROOT / 'lib')], cwd='/')
    name, contents = data.split(b'\n', 1)
    if not re.fullmatch(rb'fontlist-v[0-9.]+\.json', name) or not json.loads(contents)['ttflist']:
        raise ValueError('Missing Matplotlib font index')
    directory.mkdir(exist_ok=True, mode=0o755)
    target = directory / name.decode()
    if not target.exists() or target.read_bytes() != contents:
        with tempfile.NamedTemporaryFile(dir=directory, delete=False) as out:
            out.write(contents)
        Path(out.name).chmod(0o644)
        Path(out.name).replace(target)


def prepare_player():
    # Keep private releases under /var/lib untouched. Publish only the manifest allowlist.
    manifest = json.loads((PATCH / 'public/practice-player/release.json').read_bytes())
    version = RELEASE['player']
    if not re.fullmatch('[a-f0-9]{16}', version):
        raise ValueError('Invalid player version')
    src = Path('/var/lib/taiko/practice-player') / version
    if manifest != json.loads((src / 'release.json').read_bytes()) or manifest['path'] != f'/player/{version}/index.html':
        raise ValueError('Practice player release mismatch')
    target = ROOT.parent / 'practice-player' / version
    for key, digest in manifest['files'].items():
        path = src / key
        if path.resolve(strict=True) != path or not path.is_relative_to(src) or '..' in path.parts:
            raise ValueError('Invalid player asset path')
        if sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError('Invalid player asset hash')
    for key in ['release.json', *manifest['files']]:
        run('install', '-D', '-g', 'taiko-viewer', '-m640', str(src / key), str(target / key))


def deploy_patch():
    import time
    path = Path('/etc/systemd/system/taiko-da2@viewer.service.d/viewer-pg.conf')
    previous = path.read_bytes() if path.exists() else None
    mounts = path.with_name('viewer-internal.conf')
    old_mounts = mounts.read_bytes()
    if previous == unit_bytes(path.name) and old_mounts == (HERE/mounts.name).read_bytes():
        return
    if previous is not None:
        # The verified node and guard used to live in the rehearsal directory.
        def normalize(body):
            body = re.sub(rb'/opt/taiko-da2/final-1214/(?=node |guard[.]mjs )', b'/opt/taiko-da2/runtime/', body)
            return re.sub(rb'/opt/taiko-da2/viewer-[0-9.]+-pg-[a-f0-9]{10}/server/', b'@VIEWER@/server/', body)
        if normalize(previous) != normalize(unit_bytes(path.name)):
            raise RuntimeError('Unrecognized Viewer configuration')
    try:
        install_unit(mounts.name, mounts)
        install_unit(path.name, path)
        run('systemctl','daemon-reload')
        run('systemctl','restart','taiko-da2@viewer')
        run('systemctl','start','taiko-da2-www.service')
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
        if result.get('mapping')!='song_id+difficulty' or not 0 < result['coverage']['eligible'] <= result['coverage']['simulated'] or result['total']!=1:
            raise RuntimeError('Invalid simulation mapping')
        print('Chart coverage',result['coverage'],result['dataQuality'])
        run("bash",str(HERE/"install-tja.sh"),str(PATCH))
    except BaseException:
        mounts.write_bytes(old_mounts)
        if previous is None:
            path.unlink(missing_ok=True)
        else:
            path.write_bytes(previous)
        run('systemctl','daemon-reload')
        run('systemctl','restart','taiko-da2@viewer')
        run('systemctl','start','taiko-da2-www.service')
        run('systemctl','start','taiko-da2-internal.target')
        raise


def login_edge():
    import http.client
    for name in ('taiko-da2-login.socket','taiko-da2-login@.service'):
        install_unit(name, Path('/etc/systemd/system')/name)
    run('systemctl','daemon-reload')
    run('systemctl','enable','--now','taiko-da2-login.socket')
    conn = http.client.HTTPConnection('127.0.0.1', 5225, timeout=5)
    try:
        conn.request('POST','/uploadTaikoLogin',body=b'{}',headers={'Content-Type':'application/json'})
        if conn.getresponse().status != 400:
            raise RuntimeError('Miku credential endpoint not ready')
    finally:
        conn.close()
    site = BASE / SITES['upload'][0]
    before = site.read_text()
    if 'taiko_da2_closed' not in before:
        return
    guard = (EDGE/'upload.inc').read_text()
    if before.count(guard) != 1:
        raise RuntimeError('unrecognized upload maintenance guard')
    prior = Path(tempfile.mkdtemp(prefix='taiko-login-edge-',dir='/root'))/site.name
    shutil.copy2(site,prior)
    try:
        tmp = site.with_suffix('.taiko-new')
        shutil.copy2(site,tmp)
        tmp.write_text(before.replace(guard,''))
        tmp.replace(site)
        run(NGINX,'-t','-c',CONF)
        run(NGINX,'-c',CONF,'-s','reload')
    except BaseException:
        shutil.copy2(prior,site)
        raise


def message_edge():
    ws = BASE / 'taiko-onebot.conf'
    changed = {}
    if public_api_ready():
        site = BASE / SITES['sakura'][0]
        before = site.read_text()
        if 'taiko_da2_closed' in before:
            guard = (EDGE / 'sakura.inc').read_text()
            if before.count(guard) != 1:
                raise RuntimeError('unrecognized score maintenance guard')
            changed[site] = before.replace(guard, '')
    for site in ('viewer', 'forum'):
        path = BASE / SITES[site][0]
        text = path.read_text()
        updated = text.replace('alias /home/sigaer/taiko/output/qq_markdown_cache/;',
                               'alias /var/cache/taiko-da2-qq/;')
        if 'alias /var/cache/taiko-da2-qq/;' not in updated:
            raise RuntimeError('unrecognized QQ image alias')
        if site == 'viewer' and SOCKET in text:
            # A Bot-only release must not move the Viewer asset directory.
            updated = strip_retired_rules(updated)
        if text != updated:
            changed[path] = updated
    if not ws.exists() or ws.read_text() != (HERE / ws.name).read_text():
        if ws.exists() and '$taiko_onebot_allowed' not in ws.read_text():
            raise RuntimeError('unrelated OneBot listener')
        changed[ws] = (HERE / ws.name).read_text()
    if not changed:
        return
    prior = Path(tempfile.mkdtemp(prefix='taiko-message-edge-', dir='/root'))
    try:
        for path, body in changed.items():
            tmp = path.with_suffix('.taiko-new')
            if path.exists():
                shutil.copy2(path, prior/path.name)
                shutil.copy2(path, tmp)
            tmp.write_text(body)
            tmp.replace(path)
        run(NGINX, '-t', '-c', CONF)
        run(NGINX, '-c', CONF, '-s', 'reload')
    except BaseException:
        for path in changed:
            if (prior/path.name).exists():
                shutil.copy2(prior/path.name, path)
            elif path == ws and path.exists() and path.read_text() == changed[path]:
                path.unlink()
        raise


def bot_runtime():
    # -I subprocesses do not inherit sys.path from the parent launcher.
    env = ROOT.parent / 'bot-env'
    if not (env/'bin/python').exists():
        run('/usr/bin/python3','-I','-m','venv','--without-pip',str(env))
    site = env/'lib/python3.11/site-packages'
    # Background commands without a mount must use the same verified wheel.
    # Replace the path file atomically, including for concurrently spawned jobs.
    path = site/'taiko.pth'
    body = (
        f'{PACKAGE}/bot\n{ROOT}/lib\n{ROOT}/ops\n'
        '/opt/taiko-da2/current/lib/python3.11/site-packages\n'
        'import sys,legacy_guard; sys.addaudithook(legacy_guard.guard)\n')
    if not path.exists() or path.read_text() != body:
        temp = path.with_suffix('.new')
        temp.write_text(body)
        temp.chmod(0o644)
        temp.replace(path)
    run(str(env/'bin/python'), '-IB', '-c', """
from importlib.util import find_spec
from pathlib import Path
import dotenv, psycopg2, numpy, legacy_guard, sys
for name in ('da2', 'taiko_bot', 'taiko_application', 'taiko_runtime', 'sakura_command_routing'):
    if not Path(find_spec(name).origin).is_relative_to(sys.argv[1]):
        raise RuntimeError('Unexpected installed package: ' + name)
""", str(PACKAGE/'bot'))


def score_consumers():
    # New socket leases pick up the verified wheel; existing leases finish
    # untouched. Reload only the residents whose package changed.
    binds = [line for line in unit_bytes('bot-business.conf').decode().splitlines()
             if line.startswith('BindReadOnlyPaths=') and line.endswith(f':{ROOT}/bot')]
    if len(binds) != 1:
        raise RuntimeError('Missing score runtime')
    body = '[Service]\n' + binds[0] + '\n'
    changed = []
    units = ['taiko-da2-dashboard@',
             'taiko-da2-practice','taiko-da2@worker','taiko-da2@timer','taiko-da2@sync']
    makina = ROOT.parent / 'makina'
    if (makina/'catalog.py').exists():
        units.extend(['taiko-da2-makina-catalog@','taiko-da2-makina-knowledge@'])
    for unit in units:
        path = Path('/etc/systemd/system') / f'{unit}.service.d' / 'score-reader.conf'
        if path.exists() and path.read_text() == body:
            continue
        path.parent.mkdir(mode=0o755, exist_ok=True)
        tmp = path.with_suffix('.new')
        tmp.write_text(body)
        tmp.chmod(0o644)
        tmp.replace(path)
        changed.append(unit)
    return changed


WORKERS = ('read', 'compute', 'account')


def renew_workers(root, services, sockets):
    """Load the new package into the Viewer workers. Requests in progress are finished."""
    for worker in WORKERS:
        service, socket = f'taiko-da2-{worker}.service', f'taiko-da2-{worker}.socket'
        template = root / f'taiko-da2-{worker}@.service'
        if sockets[socket]:
            # A listening socket keeps its old Accept= mode until it is reopened.
            run('systemctl','stop',socket)
            if template.exists():
                # Before 0.48.25 every connection started its own instance.
                template.unlink()
                shutil.rmtree(template.with_name(template.name + '.d'), ignore_errors=True)
                run('systemctl','daemon-reload')
                sp.run(['systemctl','reset-failed',f'taiko-da2-{worker}@*'])
        if worker == 'account':
            run('systemctl','enable',socket)
        run('systemctl','start',socket)
        restart = services[service] or os.environ.get('TAIKO_DA2_COLD') == '1'
        run('systemctl','restart' if restart else 'start',service)
        run('systemctl','is-active',service)


def bot_units():
    # Install the launcher, service templates and wheel mounts together. An
    # incoming connection must not see a new launcher with the old mount.
    root = Path('/etc/systemd/system')
    cold = os.environ.get('TAIKO_DA2_COLD') == '1'
    bot = root / 'taiko-da2@bot.service.d'
    for name in ('taiko-da2-internal.target', 'taiko-da2@.service',
                 'taiko-da2-backup.service', 'taiko-da2-watch.service'):
        install_unit(name, root / name)
    services = {name: install_unit(name, root / name) for name in (f'taiko-da2-{w}.service' for w in WORKERS)}
    sockets = {name: install_unit(name, root / name) for name in (f'taiko-da2-{w}.socket' for w in WORKERS)}
    assets = install_unit('bot-internal.conf', bot / 'bot-internal.conf')
    business = install_unit('bot-business.conf', bot / 'bot-business.conf')
    changed = score_consumers()
    run('systemctl','daemon-reload')
    recheck_first_launch(PACKAGE / 'bot')
    renew_workers(root, services, sockets)
    makina = ROOT.parent / 'makina/catalog.py'
    if makina.exists():
        updated = install_unit('makina/catalog.py', makina)
        if cold or updated or 'taiko-da2-makina-catalog@' in changed:
            # The adapter holds one connection for its entire lifetime.
            # Close that lease before reconnecting to the single-slot socket.
            service = 'taiko-da2-makina.service'
            if sp.run(['systemctl', 'is-active', '--quiet', service]).returncode == 0:
                run('systemctl', 'stop', service)
                try:
                    run('systemctl', 'stop', 'taiko-da2-makina-catalog@*.service')
                finally:
                    run('systemctl', 'start', service)
    # During a cold upgrade all writers were stopped before the DDL.
    # Retrying after a partial install may find all unit files unchanged
    # even though none of those services has loaded the new package yet.
    for service in ('taiko-da2@worker', 'taiko-da2@timer', 'taiko-da2@sync'):
        if cold or service in changed:
            recheck_first_launch(PACKAGE / 'bot')
            run('systemctl','restart',service)
            run('systemctl','is-active',service)
    if cold or assets or business:
        recheck_first_launch(PACKAGE / 'bot')
        run('systemctl','restart','taiko-da2@bot.service')
        run('systemctl','is-active','taiko-da2@bot.service')
        if not cold:
            run('systemctl','start','taiko-da2-internal.target')


def install_read_services(cold):
    # Keep live_edge.run's isolated PATH, forwarding only the cold-start flag.
    # Its 20 s limit is shorter than a single title refresh (up to 29 s).
    env = {'PATH': '/usr/bin:/bin:/usr/sbin:/sbin', 'TAIKO_DA2_COLD': '1' if cold else '0'}
    sp.run(['bash', str(HERE / 'install-public.sh'), str(PACKAGE / 'bot')],
           check=True, env=env, timeout=120)
    sp.run(['bash', str(HERE / 'loopback/install.sh')], check=True, env=env, timeout=20)


def main():
    if Path('/run/taiko-da2-edge.open').exists() or not all(
        Path('/etc/taiko-da2', name).is_file() for name in ('accepted-run.env','internal.env','maintenance')):
        raise RuntimeError('PG scope missing')
    # A database migration requires a cold start: the old services must stay
    # stopped until the new artifacts and the new schema are both ready.
    cold = os.environ.get('TAIKO_DA2_COLD') == '1'
    if sys.argv[1:] not in (['bot', BOT_VERSION], ['viewer', VIEWER_VERSION]):
        raise RuntimeError('Unknown release')
    verify_runtime()
    if sys.argv[1:] == ['bot', BOT_VERSION]:
        verify_bot()
    if cold:
        run('systemctl','is-active','taiko-da2-pg.service')
    else:
        run('systemctl','start','taiko-da2-internal.target')
        for name in ('pg.service','@bot','@viewer','@worker','@sync','@timer','read.socket','compute.socket'):
            run('systemctl','is-active','taiko-da2'+('' if name.startswith('@') else '-')+name)
    if sys.argv[1:] == ['bot', BOT_VERSION]:
        prepare_plot_fonts(HERE / 'plot-fonts')
        for path in ('/etc/taiko-da2/onebot-auth.inc', '/etc/taiko-da2/onebot-peers.inc',
                     '/etc/credstore.encrypted/taiko-da2/taiko-qq','/etc/credstore.encrypted/taiko-da2/taiko-wahlap'):
            if not Path(path).stat().st_size or Path(path).stat().st_mode & 0o077:
                raise RuntimeError('invalid message credentials')
        bot_runtime()
        run("install","-m644",str(HERE/"taiko-bot-proxy.conf"),"/etc/tmpfiles.d/")
        run("systemd-tmpfiles","--create","/etc/tmpfiles.d/taiko-bot-proxy.conf")
        bot_units()
        import socket
        import time
        for _ in range(60):
            try:
                with socket.create_connection(('127.0.0.1', 37563), timeout=1):
                    break
            except OSError:
                time.sleep(.5)
        else:
            raise RuntimeError('message transport did not start')
        install_read_services(cold)
        message_edge()
        login_edge()
        for task in ('catalog','practice','storage-maintenance','tmp-cleanup'):
            for ext in ('timer','service'):
                run('install','-m644',str(HERE/f'taiko-da2-{task}.{ext}'),'/etc/systemd/system/')
        run('systemctl','daemon-reload')
        run('systemctl','enable','--now','taiko-da2-practice.timer','taiko-da2-catalog.timer',
            'taiko-da2-storage-maintenance.timer','taiko-da2-tmp-cleanup.timer')
        run('systemctl','is-active','taiko-da2@bot')
        print('Bot', BOT_VERSION, BOT_HASH[:10], 'PG active')
        return
    if sys.argv[1:] != ['viewer', VIEWER_VERSION] or json.loads((PATCH/'server/package.json').read_text())['version'] != VIEWER_VERSION:
        raise RuntimeError('Unknown release')
    verify(PATCH, ['./server','./public'], PATCH_HASH)
    for unit in ('taiko-da2-www.socket', 'taiko-da2-www.service',
                 'taiko-da2-dashboard.socket', 'taiko-da2-dashboard@.service'):
        run('install','-m644',str(HERE/unit),'/etc/systemd/system/')
    run('systemctl','daemon-reload')
    run('systemctl','enable','--now','taiko-da2-www.socket','taiko-da2-dashboard.socket')
    if not cold:
        run('curl','--noproxy','*','--unix-socket',SOCKET,'--max-time','10','-fsS','-o','/dev/null','http://'+HOST+'/api/forum/home')
    prepare_player()
    deploy_patch()
    switch()
    for file in HERE.glob('taiko-da2-https.*'):
        run('install','-m644',str(file),'/etc/systemd/system/')
    run('systemctl','daemon-reload')
    run('systemctl','enable','--now','taiko-da2-https.timer')
    for uri in ('/', '/api/forum/home', '/api/account/auth/me', '/api/content/songs'):
        result=sp.check_output(['curl','--noproxy','*','--max-time','15','-fsS','-o','/dev/null',
                                '-w','%{http_code} %{remote_ip} %{ssl_verify_result}','https://'+HOST+uri],text=True)
        code,ip,tls=result.split()
        if (code,tls)!=('200','0'):
            raise RuntimeError('Public HTTPS unavailable')
        print(HOST+uri,code,ip,'tls',tls)
    for route in ('bindings/current','manual','songs/create','songs/update','songs/import','songs/delete'):
        status = sp.check_output(['curl','--noproxy','*','--max-time','10','-sS','-o','/dev/null','-w','%{http_code}',
                                  '-H','Content-Type: application/json','--data','{}',
                                  'https://'+HOST+'/api/account/'+route], text=True)
        if status != '401':
            raise RuntimeError('Unexpected unauthenticated status on '+route+': '+status)
    print('Account routes require authentication')


if __name__ == '__main__':
    main()
