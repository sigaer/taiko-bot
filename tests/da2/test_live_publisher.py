from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

import pytest


@pytest.fixture
def publisher(monkeypatch):
    src = Path(__file__).resolve().parents[2] / "maintenance/da2/production/publish.py"
    spec = spec_from_file_location("live_publisher", src)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_upgrades_socket_site_and_keeps_internal_boundary(publisher):
    p = publisher
    site = """server_name viewer.sakura-bot.cn;
    if ($uri ~* ^/api/account/(?:manual|songs/(?:create|update|import|delete))(?:/|$)) { return 403; }
    if ($uri ~* ^/taiko-api/guide/) { return 403; }
    proxy_pass http://unix:/run/taiko-da2-www.sock:;
    alias /opt/taiko-da2/final-1214/public/_nuxt/;
    """
    output = p.render("viewer", site)
    assert output == p.render("viewer", output)
    assert output.count("return 403;") == 1 and "internal" in output
    assert str(p.PATCH / "public/_nuxt") in output and p.SOCKET in output


def test_installed_services_use_same_package(publisher):
    p = publisher
    for name in ("bot-business.conf", "taiko-da2-account.service", "taiko-da2-login@.service"):
        assert str(p.PACKAGE / "bot").encode() in p.unit_bytes(name)
    for job in ("watch", "backup"):
        data = p.unit_bytes(f"taiko-da2-{job}.service")
        assert f"BindReadOnlyPaths={p.PACKAGE}/bot/da2:".encode() in data
        assert b'User=taiko-pg' in data
    assert str(p.PATCH / "server/index.mjs").encode() in p.unit_bytes("viewer-pg.conf")


def test_installed_unit_is_stable_on_second_publish(publisher, tmp_path):
    unit = tmp_path / "bot-business.conf"
    assert publisher.install_unit(unit.name, unit)
    assert not publisher.install_unit(unit.name, unit)
    assert b"@PACKAGE@" not in unit.read_bytes()
    unit.write_text("old build")
    assert publisher.install_unit(unit.name, unit)
    assert unit.read_bytes() == publisher.unit_bytes(unit.name)


def test_service_updates_load_matching_paths_before_any_restart(publisher, monkeypatch):
    calls = []

    def install(name, path):
        calls.append(name)
        return True

    def mounts():
        calls.append('wheel mounts')
        return ['taiko-da2@worker', 'taiko-da2@timer', 'taiko-da2@sync']

    monkeypatch.setattr(publisher, 'install_unit', install)
    monkeypatch.setattr(publisher, 'score_consumers', mounts)
    monkeypatch.setattr(publisher, 'renew_workers', lambda *args: calls.append('workers'))
    monkeypatch.setattr(publisher, 'run', lambda *args: calls.append(args[1]))
    publisher.bot_units()
    assert calls.count('daemon-reload') == 1
    reload = calls.index('daemon-reload')
    for name in ('taiko-da2@.service', 'taiko-da2-read.service', 'taiko-da2-compute.service',
                 'taiko-da2-account.service', 'taiko-da2-read.socket', 'bot-business.conf', 'wheel mounts'):
        assert calls.index(name) < reload < calls.index('workers') < calls.index('restart')
    assert calls.count('restart') == 4


@pytest.mark.parametrize('first', [True, False])
def test_workers_reopen_their_socket_once_and_restart_for_a_new_package(publisher, monkeypatch, tmp_path, first):
    calls = []
    monkeypatch.setattr(publisher, 'run', lambda *args: calls.append(args[1:]))
    monkeypatch.setattr(publisher.sp, 'run', lambda args: calls.append(tuple(args[1:])))
    old = [tmp_path / f'taiko-da2-{name}@.service' for name in publisher.WORKERS]
    if first:
        for template in old:
            template.write_text('one instance per connection')
            template.with_name(template.name + '.d').mkdir()
    publisher.renew_workers(tmp_path, {f'taiko-da2-{n}.service': True for n in publisher.WORKERS},
                            {f'taiko-da2-{n}.socket': first for n in publisher.WORKERS})
    assert not list(tmp_path.iterdir())
    for name in publisher.WORKERS:
        socket, service = f'taiko-da2-{name}.socket', f'taiko-da2-{name}.service'
        assert (('stop', socket) in calls) is first
        assert calls.index(('start', socket)) < calls.index(('restart', service)) < calls.index(('is-active', service))
        if first:
            assert calls.index(('stop', socket)) < calls.index(('start', socket))
    assert (('daemon-reload',) in calls) is first


def test_workers_have_one_listener_and_the_same_limits(publisher):
    """The parent accepts connections itself, so systemd must not start instances."""
    from da2.ops.warm import SERVICES

    assert set(SERVICES) == set(publisher.WORKERS)
    for name, service in SERVICES.items():
        socket = publisher.unit_bytes(f'taiko-da2-{name}.socket').decode()
        assert f'ListenStream={service.path}\n' in socket and 'Accept=no' in socket
        unit = publisher.unit_bytes(f'taiko-da2-{name}.service').decode()
        assert f'-m da2.ops.warm {name}\n' in unit
        assert f'BindReadOnlyPaths={publisher.PACKAGE}/bot:' in unit
        assert 0 < service.spare < service.limit


@pytest.mark.parametrize('mount_changed,code_changed,active,renew', [
    (True, False, True, True),
    (False, True, True, True),
    (False, False, True, False),
    (True, True, False, False),
])
def test_makina_renews_only_active_changed_lease(
    publisher, monkeypatch, tmp_path, mount_changed, code_changed, active, renew,
):
    from types import SimpleNamespace

    calls = []
    code = tmp_path / 'makina/catalog.py'
    code.parent.mkdir()
    code.touch()
    monkeypatch.setattr(publisher, 'ROOT', tmp_path / 'runtime')
    monkeypatch.setattr(publisher, 'install_unit', lambda name, path: code_changed and path == code)
    monkeypatch.setattr(publisher, 'score_consumers',
                        lambda: ['taiko-da2-makina-catalog@'] if mount_changed else [])
    monkeypatch.setattr(publisher.sp, 'run', lambda args: SimpleNamespace(returncode=int(not active)))
    monkeypatch.setattr(publisher, 'run', lambda *args: calls.append(args))
    publisher.bot_units()
    actions = [call[1:] for call in calls if 'makina' in call[-1]]
    assert actions == ([
        ('stop', 'taiko-da2-makina.service'),
        ('stop', 'taiko-da2-makina-catalog@*.service'),
        ('start', 'taiko-da2-makina.service'),
    ] if renew else [])
