"""Exercise the pre-install check and service decisions, never a deploy entry point."""
from hashlib import sha256
import inspect
from pathlib import Path
import shlex
import subprocess
import sys
from unittest.mock import patch

import pytest

from test_makina_r2c_release_audit import _publisher


ROOT = Path(__file__).resolve().parents[2]
DEPLOY = ROOT / 'scripts/deploy_taiko.sh'
RUNTIME = ('./node', './guard.mjs', './launch.py')
SOURCE = './taiko_bot/makina/release_calendar.py'
CANDIDATE = {SOURCE: b"STARTS = '2027-01-04'\nraise AssertionError('must not execute')",
             './da2/sql/growth_011.sql': b'-- synthetic'}


def digest(files):
    rows = ''.join(f'{sha256(body).hexdigest()}  {name}\n' for name, body in sorted(files.items()))
    return sha256(rows.encode()).hexdigest()


def release(tmp_path, version='99.2.1', directory='99.2.1', extra=None):
    p, _, calls = _publisher(tmp_path)
    runtime = {name: name.encode() for name in RUNTIME}
    files = {'./taiko_bot/__init__.py': b'# synthetic',
             f'./taiko_bot-{directory}.dist-info/METADATA': f'Name: taiko-bot\nVersion: {version}\n\n'.encode()}
    files.update(extra or {})
    p.RELEASE['runtime'] = digest(runtime)
    p.RELEASE['bot'] = {'version': '99.2.1', 'sha256': digest(files)}
    p.BOT_VERSION, p.PACKAGE, p.BOT_HASH = p.artifact('bot')
    bot = p.PACKAGE / 'bot'
    for base, rows in ((p.ROOT, runtime), (bot, files)):
        for name, data in rows.items():
            (base / name).parent.mkdir(parents=True, exist_ok=True)
            (base / name).write_bytes(data)
    for item in (p.PACKAGE, *p.PACKAGE.rglob('*')):
        item.chmod(0o755 if item.is_dir() else 0o644)

    def checksum(command, *, cwd):
        assert cwd in (p.ROOT, bot)
        assert command[command.index('verify') + 1:] == (list(RUNTIME) if cwd == p.ROOT else ['.'])
        calls.append(cwd)
        return digest({'./' + f.relative_to(cwd).as_posix(): f.read_bytes()
                       for f in cwd.rglob('*') if f.is_file()}).encode()

    p.sp.check_output = checksum
    return p, bot, calls


def preflight(p, component, version):
    # Extract only the embedded Python. No shell, lock file or installed path.
    before, after = DEPLOY.read_text().split("<<'PYTHON'\n", 1)
    check, rest = after.split('\nPYTHON\n', 1)
    assert '\ninstall ' not in before and rest.startswith('install ')
    argv = ['-', str(p.HERE), component, version]
    with patch.dict(sys.modules, publish=p), patch.object(sys, 'argv', argv), patch.object(sys, 'path', []):
        exec(compile(check, str(DEPLOY), 'exec'), {})


def test_version_and_both_artifacts_checked_before_copy_then_rechecked(tmp_path, monkeypatch):
    p, bot, calls = release(tmp_path, extra=CANDIDATE)
    monkeypatch.setitem(p.verify_transition.__globals__, '_active_bot', lambda: bot)
    with pytest.raises(SystemExit, match='manifest and version disagree'):
        preflight(p, 'bot', '99.2.0')
    preflight(p, 'viewer', p.VIEWER_VERSION)
    with pytest.raises(SystemExit, match='manifest and version disagree'):
        preflight(p, 'viewer', '99.2.0')
    assert not calls
    preflight(p, 'bot', p.BOT_VERSION)
    assert calls == [p.ROOT, bot]
    # An approved preflight cannot serve as proof at process start.
    startup = inspect.getsource(p.main)
    assert startup.index('verify_runtime()') < startup.index('verify_bot()') < startup.index('bot_runtime()')
    for path, recheck in ((bot / 'taiko_bot/__init__.py', p.verify_bot),
                          (p.ROOT / 'guard.mjs', p.verify_runtime)):
        old = path.read_bytes()
        path.write_bytes(old + b' altered')
        with pytest.raises(RuntimeError, match='Unverified artifact'):
            preflight(p, 'bot', p.BOT_VERSION)
        with pytest.raises(RuntimeError, match='Unverified artifact'):
            recheck()
        path.write_bytes(old)


@pytest.mark.parametrize('version,directory', [('99.2.0', '99.2.1'), ('99.2.1', '99.2.0')])
def test_matching_digests_do_not_mask_wrong_wheel_version(tmp_path, version, directory, monkeypatch):
    p, bot, calls = release(tmp_path, version, directory, extra=CANDIDATE)
    monkeypatch.setitem(p.verify_transition.__globals__, '_active_bot', lambda: bot)
    with pytest.raises(RuntimeError, match='version'):
        preflight(p, 'bot', p.BOT_VERSION)
    assert calls == [p.ROOT, bot]


def test_cold_restart_allows_title_refresh_and_stops_on_probe_timeout(tmp_path):
    p, _, calls = _publisher(tmp_path)

    def timeout(command, **opts):
        assert command[1] == str(p.HERE / 'install-public.sh')
        calls.append(command)
        lines = Path(command[1]).read_text().splitlines()
        probes = [shlex.split(line.split('|')[0]) for line in lines if 'curl ' in line]
        assert [args[-1].split('/')[-1] for args in probes] == ['titles', 'song_data']
        limits = [int(args[args.index('--max-time') + 1]) for args in probes]
        assert limits[0] > 29 and 45 + sum(limits) < opts['timeout'] <= 120
        raise subprocess.TimeoutExpired(command, opts['timeout'])

    p.sp.run = timeout
    with pytest.raises(subprocess.TimeoutExpired):
        p.install_read_services(True)
    assert len(calls) == 1


@pytest.mark.parametrize('cold,changed', [(False, False), (False, True), (True, False), (True, True)])
def test_read_services_retry_after_mount_written_before_restarts(tmp_path, cold, changed):
    p, _, calls = _publisher(tmp_path)
    p.PACKAGE = tmp_path / 'package'
    assert 'install_read_services(cold)' in inspect.getsource(p.main)
    p.sp.run = lambda command, **opts: calls.append((command, opts))
    p.install_read_services(cold)
    public, loopback = calls
    assert public[0] == ['bash', str(p.HERE / 'install-public.sh'), str(p.PACKAGE / 'bot')]
    assert loopback[0] == ['bash', str(p.HERE / 'loopback/install.sh')]
    assert loopback[1]['timeout'] == 20
    # Derive the flag solely from the explicit child environment.
    # Never start either installation script.
    actions = []
    for command, opts in calls:
        assert opts['check'] is True
        assert opts['env'] == {'PATH': '/usr/bin:/bin:/usr/sbin:/sbin', 'TAIKO_DA2_COLD': str(int(cold))}
        script = Path(command[1]).read_text()
        fragment = script.split('systemctl enable --now ', 1)[1].split('\n', 1)[1].split('for attempt', 1)[0]
        # Only the decision block runs, with a builtin recorder and empty PATH.
        mock = 'systemctl() { printf "%s\\n" "$*"; }\n'
        env = dict(opts['env'], PATH=str(tmp_path), titles_changed=str(int(changed)),
                   public_changed=str(int(changed)), changed=str(int(changed)))
        actions.extend(subprocess.check_output(
            ['/bin/bash', '--noprofile', '--norc', '-euc', mock + fragment],
            cwd=tmp_path, env=env, text=True).splitlines())
    assert actions == ([
        'try-restart taiko-da2-titles.service',
        'enable taiko-da2-public.service',
        'restart taiko-da2-public.service',
        'try-restart taiko-da2-loopback@worker.service taiko-da2-loopback@sync.service',
    ] if cold or changed else ['enable taiko-da2-public.service', 'start taiko-da2-public.service'])
