from pathlib import Path

import pytest

from da2.capture_sqlite import capture
from da2.import_growth import scopes
from da2.ops.access import plan, credential


@pytest.fixture
def sources(tmp_path, monkeypatch):
    monkeypatch.setenv("DA2_TEST_SOCKET", str(tmp_path))
    root = tmp_path / "players"
    root.mkdir()
    (root / "player-YQ.sqlite3").write_bytes(b"alpha")
    (root / "player-Yg.sqlite3").write_bytes(b"beta")
    pubs = tmp_path / "pub"
    (pubs / "src").mkdir(parents=True)
    (pubs / "src" / "practice-evidence.sqlite3").write_bytes(b"practice")
    ledger = tmp_path / "growth.sqlite3"
    ledger.write_bytes(b"ledger")
    return tmp_path / "copy", root, pubs, ledger, dict(portfolio=2, practice=1, growth=1)


def test_scope_bound_capture(sources):
    capture(*sources)
    root = sources[0]
    stamp, groups, _ = scopes(root)
    assert len(stamp) == 64 and set(groups["portfolio"]) == {"a", "b"}
    a, b = groups["portfolio"].values()
    x, y = a.read_bytes(), b.read_bytes()
    a.write_bytes(y)
    b.write_bytes(x)
    with pytest.raises(ValueError, match="unsealed"):
        scopes(root)


@pytest.mark.parametrize("suffix", ["-wal", "-journal", "-shm"])
def test_reject_sidecars(sources, suffix):
    Path(str(sources[3]) + suffix).touch()
    with pytest.raises(ValueError, match="sidecar"):
        capture(*sources)
    assert not (sources[0] / "sealed").exists()


def test_wrong_inventory(sources):
    with pytest.raises(ValueError, match="inventory"):
        capture(*sources, approved={sources[3]})
    assert not sources[0].exists()


def test_pool_headroom_and_key_permissions(tmp_path, monkeypatch):
    monkeypatch.setenv("CREDENTIALS_DIRECTORY", str(tmp_path))
    f = tmp_path / "da2-bot"
    f.write_bytes(b"A" * 48)
    f.chmod(0o640)
    with pytest.raises(ValueError):
        credential("bot")
    f.chmod(0o400)
    assert credential("bot") == "A" * 48
    assert plan(100, 3)["headroom"] == 25
    with pytest.raises(ValueError):
        plan(94, 3)
