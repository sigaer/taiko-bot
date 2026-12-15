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
    for name in ("bot-business.conf", "taiko-da2-account@.service", "taiko-da2-login@.service"):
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
    monkeypatch.setattr(publisher, 'run', lambda *args: calls.append(args[1]))
    publisher.bot_units()
    assert calls.count('daemon-reload') == 1
    reload = calls.index('daemon-reload')
    for name in ('taiko-da2@.service', 'taiko-da2-read@.service', 'taiko-da2-compute@.service',
                 'bot-business.conf', 'wheel mounts'):
        assert calls.index(name) < reload < calls.index('restart')
    assert calls.count('restart') == 4
