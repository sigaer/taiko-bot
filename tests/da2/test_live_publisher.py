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
    assert str(p.PATCH / "server/index.mjs").encode() in p.unit_bytes("viewer-pg.conf")


def test_installed_unit_is_stable_on_second_publish(publisher, tmp_path):
    unit = tmp_path / "bot-business.conf"
    assert publisher.install_unit(unit.name, unit)
    assert not publisher.install_unit(unit.name, unit)
    assert b"@PACKAGE@" not in unit.read_bytes()
    unit.write_text("old build")
    assert publisher.install_unit(unit.name, unit)
    assert unit.read_bytes() == publisher.unit_bytes(unit.name)
