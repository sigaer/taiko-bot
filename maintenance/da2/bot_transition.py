"""Check the Bot release transition without importing a staged application as root."""
import ast
from datetime import date, datetime
from hashlib import sha256
import json
import os
from pathlib import Path
import stat
import subprocess
from zoneinfo import ZoneInfo

CALENDAR = 'taiko_bot/makina/release_calendar.py'
# The original application, the reviewed guard and obsolete rehearsals all
# say 0.51.1. A new fallback requires re-running the migration round trip.
STATEMENT_SHA256 = '0081ad57a3283f465366be91f38993d3166df3410bcf26caa1359105248c5fde'
PHASE = 'APPROVED_BOT_PHASE'
STATEMENT = 'APPROVED_ROLLBACK_STATEMENT'


def _check_files(bot):
    if bot.resolve(strict=True) != bot:
        raise RuntimeError('Bot installation must use its real path')
    for path in (bot.parent, bot, *bot.rglob('*')):
        info = path.lstat()
        mode = info.st_mode
        # find -type f in the tree digest cannot see symlinks or special files.
        allowed = (0o755,) if stat.S_ISDIR(mode) else (0o644, 0o755)
        if (not (stat.S_ISDIR(mode) or stat.S_ISREG(mode))
                or info.st_uid != os.geteuid() or stat.S_IMODE(mode) not in allowed or path.suffix == '.pyc'):
            raise RuntimeError('Unexpected Bot file type, owner or permissions')


def _check_rollback(bot, version, digest):
    source = Path(os.environ.get(STATEMENT, ''))
    if (not source.is_absolute() or source.resolve(strict=True) != source
            or not source.is_file() or source.stat().st_mode & 0o077
            or source.stat().st_uid != os.geteuid()):
        raise RuntimeError('Private rollback statement required')
    data = source.read_bytes()
    if sha256(data).hexdigest() != STATEMENT_SHA256:
        raise RuntimeError('Protected rollback must use the reviewed statement')
    # The pinned statement identifies the entire installed tree. verify_bot
    # independently hashes that tree, including every unchanged original file.
    meta = json.loads(data)
    if (meta['bot'] != dict(version=version, sha256=digest)
            or meta['original']['version'] != version or meta['original']['sha256'] == digest
            or (bot / CALENDAR).exists()):
        raise RuntimeError('Protected rollback does not match the approval')


def _shanghai_today():
    return datetime.now(ZoneInfo('Asia/Shanghai')).date()


def _anchor(bot):
    # Read the literal in the exact approved installation. Never import its runtime.
    module = ast.parse((bot / CALENDAR).read_bytes())
    stores = [n for n in ast.walk(module) if isinstance(n, ast.Name)
              and n.id == 'STARTS' and not isinstance(n.ctx, ast.Load)]
    values = [n.value for n in module.body if isinstance(n, ast.Assign) and n.targets == stores]
    if len(stores) != 1 or len(values) != 1 or not isinstance(values[0], ast.Constant):
        raise RuntimeError('Expected a single release calendar literal')
    value = values[0].value
    anchor = date.fromisoformat(value)
    if anchor.weekday() or anchor.isoformat() != value:
        raise RuntimeError('Expected an ISO Monday')
    return anchor


def _check_calendar(bot):
    anchor = _anchor(bot)
    if os.environ[PHASE] == 'first' and anchor <= _shanghai_today():
        raise RuntimeError('First rollout needs a future Shanghai Monday')


def _candidate_files(bot):
    if not (bot / CALENDAR).is_file() or not (bot / 'da2/sql/growth_011.sql').is_file():
        raise RuntimeError('Expected the approved R2 candidate')


def recheck_first_launch(bot):
    # A transition can straddle a Shanghai Monday while the units are installed.
    if os.environ.get(PHASE) == 'first':
        _check_calendar(bot)


def _active_bot():
    pid = subprocess.check_output(
        ['/usr/bin/systemctl', 'show', 'taiko-da2@bot.service', '--property=MainPID', '--value'],
        env={'PATH': '/usr/bin:/bin'}, timeout=10).strip()
    if not pid.isdigit() or int(pid) <= 1:
        raise RuntimeError('A warm update needs a running Bot')
    # Keep /proc/.../root intact to read the service's private bind mount.
    return Path(f'/proc/{int(pid)}/root/opt/taiko-da2/runtime/bot')


def verify_transition(bot, version, digest):
    phase = os.environ.get(PHASE)
    if os.environ.get('TAIKO_DA2_COLD') != '1':
        pins = (PHASE, STATEMENT, 'APPROVED_BOT_VERSION', 'APPROVED_BOT_SHA256', 'INSTALLED_BOT')
        if os.environ.get('TAIKO_DA2_COLD', '0') != '0' or any(key in os.environ for key in pins):
            raise RuntimeError('A pinned transition must use cold mode')
        if tuple(map(int, version.split('.'))) <= (0, 51, 1):
            raise RuntimeError('Legacy Bot needs a protected cold rollback')
        _check_files(bot)
        _candidate_files(bot)
        current = _active_bot()
        if (not (current / CALENDAR).is_file() or _anchor(current) != _anchor(bot)
                or current != _active_bot()):
            raise RuntimeError('A warm update must preserve the running R2 calendar')
        return
    if (phase not in ('first', 'resume', 'rollback')
            or os.environ.get('APPROVED_BOT_VERSION') != version
            or os.environ.get('APPROVED_BOT_SHA256') != digest
            or os.environ.get('INSTALLED_BOT') != str(bot)):
        raise RuntimeError('Cold Bot switch requires the approved phase, version, digest and path')
    _check_files(bot)
    if phase == 'rollback':
        _check_rollback(bot, version, digest)
    else:
        if STATEMENT in os.environ:
            raise RuntimeError('Expected the approved R2 candidate')
        _candidate_files(bot)
        _check_calendar(bot)
