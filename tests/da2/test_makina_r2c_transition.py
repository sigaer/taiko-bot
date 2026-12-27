"""Synthetic releases only. Never invoke the shell or a service."""
from datetime import date
from hashlib import sha256
import json
import os
from unittest.mock import Mock, patch

import pytest

from test_makina_r2c_cold import CANDIDATE, DEPLOY, SOURCE, preflight, release


MONDAY = date(2027, 1, 4)
SUNDAY = date(2027, 1, 3)


def approval(p, phase, **values):
    return dict(TAIKO_DA2_COLD='1', APPROVED_BOT_VERSION=p.BOT_VERSION,
                APPROVED_BOT_SHA256=p.BOT_HASH, INSTALLED_BOT=str(p.PACKAGE / 'bot'),
                APPROVED_BOT_PHASE=phase, **values)


def verify_both(p):
    preflight(p, 'bot', p.BOT_VERSION)
    p.verify_bot()


def test_cold_pins_survive_copy_and_recheck(tmp_path):
    p, bot, calls = release(tmp_path, extra=CANDIDATE)
    assert 'bot_transition' in DEPLOY.read_text().split('\nPYTHON\n', 1)[1]
    with (patch.dict(os.environ, approval(p, 'first')),
          patch.dict(p.verify_transition.__globals__, _shanghai_today=lambda: SUNDAY)):
        verify_both(p)
        assert calls == [p.ROOT, bot, bot]
        for key, value in [('APPROVED_BOT_VERSION', '99.2.2'), ('APPROVED_BOT_SHA256', p.BOT_HASH[:10] + '0' * 54),
                           ('APPROVED_BOT_PHASE', 'auto'), ('INSTALLED_BOT', str(bot.parent / 'other'))]:
            with patch.dict(os.environ, {key: value}):
                with pytest.raises(RuntimeError, match='approved'):
                    preflight(p, 'bot', p.BOT_VERSION)
                with pytest.raises(RuntimeError, match='approved'):
                    p.verify_bot()
                del os.environ[key]
                with pytest.raises(RuntimeError, match='approved'):
                    p.verify_bot()
        with patch.dict(os.environ, TAIKO_DA2_COLD='0'):
            with pytest.raises(RuntimeError, match='cold mode'):
                preflight(p, 'bot', p.BOT_VERSION)
        with patch.dict(os.environ, APPROVED_ROLLBACK_STATEMENT='stale'):
            with pytest.raises(RuntimeError, match='candidate'):
                p.verify_bot()
        with patch.dict(os.environ, APPROVED_BOT_PHASE='rollback'):
            with pytest.raises(RuntimeError, match='statement'):
                p.verify_bot()
        # The original digest ignores symlinks and mode changes.
        link = bot / 'untracked'
        link.symlink_to(bot / SOURCE)
        with pytest.raises(RuntimeError, match='permissions'):
            p.verify_bot()
        link.unlink()
        for path, mode in ((bot / SOURCE, 0o666), (bot / SOURCE, 0o600), (bot.parent, 0o700)):
            old = path.stat().st_mode
            path.chmod(mode)
            with pytest.raises(RuntimeError, match='permissions'):
                p.verify_bot()
            path.chmod(old)
        p.verify_bot()


@pytest.mark.parametrize('interval', [
    b"STARTS = '2027-01-05'", b"STARTS = '20270104'", b"STARTS = calculate()",
    b"STARTS = '2028-01-03'\nSTARTS: str = '2027-01-04'",
    b"STARTS = '2027-01-04'\nSTARTS = '2027-01-11'", b'# missing',
])
def test_bad_calendar_even_at_recovery(tmp_path, interval):
    p, _, _ = release(tmp_path, extra={**CANDIDATE, SOURCE: interval})
    with patch.dict(os.environ, approval(p, 'resume')):
        with pytest.raises(RuntimeError, match='Monday|literal'):
            preflight(p, 'bot', p.BOT_VERSION)


@pytest.mark.parametrize('sunday,monday', [(SUNDAY, MONDAY), (date(2026, 12, 27), date(2026, 12, 28))])
def test_preflight_and_last_moment_cutover(tmp_path, sunday, monday):
    extra = {**CANDIDATE, SOURCE: CANDIDATE[SOURCE].replace(MONDAY.isoformat().encode(), monday.isoformat().encode())}
    p, _, calls = release(tmp_path, extra=extra)
    day = Mock()
    with (patch.dict(os.environ, approval(p, 'first')),
          patch.dict(p.verify_transition.__globals__, _shanghai_today=day)):
        day.return_value = sunday
        verify_both(p)
        day.return_value = monday
        with pytest.raises(RuntimeError, match='future'):
            preflight(p, 'bot', p.BOT_VERSION)
        with pytest.raises(RuntimeError, match='future'):
            p.verify_bot()
        calls.clear()
        with pytest.raises(RuntimeError, match='future'):
            p.bot_units()
        assert calls == [('systemctl', 'daemon-reload')]
        calls.clear()
        day.side_effect = [sunday] * 4 + [monday]
        with pytest.raises(RuntimeError, match='future'):
            p.bot_units()
        assert ('systemctl', 'restart', 'taiko-da2@sync') in calls
        assert ('systemctl', 'restart', 'taiko-da2@bot.service') not in calls
        day.side_effect = None
        with patch.dict(os.environ, APPROVED_BOT_PHASE='resume'):
            verify_both(p)
            p.bot_units()
            assert ('systemctl', 'restart', 'taiko-da2@bot.service') in calls


def test_same_version_original_never_replaces_guarded_release(tmp_path):
    guards = {'./taiko_bot/' + name + '.py': b'# protected' for name in
              ('makina/service', 'makina/engine', 'makina/request_identity', 'runtime/player/makina')}
    original, _, _ = release(tmp_path / 'original')
    guarded, _, _ = release(tmp_path / 'protected', extra=guards)
    assert original.BOT_VERSION == guarded.BOT_VERSION and original.BOT_HASH != guarded.BOT_HASH
    meta = dict(original=original.RELEASE['bot'], bot=guarded.RELEASE['bot'],
                after={name[2:]: sha256(data).hexdigest() for name, data in guards.items()})
    statement = tmp_path / 'makina-rollback.json'
    statement.write_text(json.dumps(meta))
    statement.chmod(0o600)
    approved = approval(guarded, 'rollback', APPROVED_ROLLBACK_STATEMENT=str(statement))
    with patch.dict(os.environ, approved):
        # An unreviewed fallback cannot authorize itself with its own JSON.
        with pytest.raises(RuntimeError, match='reviewed statement'):
            guarded.verify_bot()
    pin = sha256(statement.read_bytes()).hexdigest()
    with patch.dict(os.environ, approved), patch.dict(guarded.verify_transition.__globals__, STATEMENT_SHA256=pin):
        verify_both(guarded)
        with pytest.raises(RuntimeError, match='approved'):
            preflight(original, 'bot', guarded.BOT_VERSION)
        with patch.dict(os.environ, approval(original, 'rollback')):
            with pytest.raises(RuntimeError, match='Protected'):
                original.verify_bot()
        with patch.dict(os.environ, approval(original, 'first')):
            del os.environ['APPROVED_ROLLBACK_STATEMENT']
            with pytest.raises(RuntimeError, match='candidate'):
                original.verify_bot()
        statement.chmod(0o644)
        with pytest.raises(RuntimeError, match='statement'):
            guarded.verify_bot()
        statement.chmod(0o600)
        key = 'taiko_bot/makina/service.py'
        meta['after'][key] = '0' * 64
        statement.write_text(json.dumps(meta))
        with pytest.raises(RuntimeError, match='reviewed statement'):
            guarded.verify_bot()
        del meta['after'][key]
        statement.write_text(json.dumps(meta))
        with pytest.raises(RuntimeError, match='Protected'):
            guarded.verify_bot()


def test_warm_update_requires_a_live_matching_calendar(tmp_path):
    p, bot, _ = release(tmp_path / 'normal', extra=CANDIDATE)
    _, different, _ = release(tmp_path / 'shifted', extra={**CANDIDATE, SOURCE: b"STARTS = '2027-02-01'"})
    old, no_calendar, _ = release(tmp_path / 'main')
    check = p.verify_transition.__globals__
    with patch.dict(os.environ, {}, clear=True):
        with pytest.raises(RuntimeError, match='Legacy'):
            p.verify_transition(no_calendar, '0.51.1', old.BOT_HASH)
        with pytest.raises(RuntimeError, match='candidate'):
            old.verify_bot()
        for bad in (dict(TAIKO_DA2_COLD='true'), dict(APPROVED_BOT_VERSION=p.BOT_VERSION)):
            with patch.dict(os.environ, bad):
                with pytest.raises(RuntimeError, match='cold mode'):
                    p.verify_bot()
        for state in ([no_calendar], [different], [bot, different]):
            with patch.dict(check, _active_bot=Mock(side_effect=state)):
                with pytest.raises(RuntimeError, match='preserve'):
                    p.verify_bot()
        with patch.dict(check, _active_bot=lambda: bot):
            verify_both(p)
            (bot / 'da2/sql/growth_011.sql').unlink()
            with pytest.raises(RuntimeError, match='candidate'):
                p.verify_bot()


def test_only_a_valid_service_pid_identifies_the_actual_mount(tmp_path):
    p, _, _ = release(tmp_path)
    check = p.verify_transition.__globals__
    process = Mock()
    with patch.dict(check, subprocess=process):
        for value in (b'', b'0', b'1', b'-33', b'other'):
            process.check_output.return_value = value
            with pytest.raises(RuntimeError, match='running Bot'):
                check['_active_bot']()
        process.check_output.return_value = b'12345\n'
        assert str(check['_active_bot']()) == '/proc/12345/root/opt/taiko-da2/runtime/bot'
        process.check_output.assert_called_with(
            ['/usr/bin/systemctl', 'show', 'taiko-da2@bot.service', '--property=MainPID', '--value'],
            env={'PATH': '/usr/bin:/bin'}, timeout=10)
