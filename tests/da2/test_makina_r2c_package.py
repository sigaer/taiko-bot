"""Build an isolated Bot RECORD, with the source declarations and no production artifacts."""
import base64
import csv
from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import tomllib

import pytest


ROOT = Path(__file__).resolve().parents[2]
ADDITIONS = {f"da2/sql/growth_{i:03}.sql" for i in range(6, 12)}
VERSION = "99.0.1"  # Only in the temporary export.


def test_staged_rehearsal_checks_the_build_digest_before_loading_fixtures(tmp_path):
    from maintenance.da2.makina_rollback import inventory, tree_hash
    from r2c_upgrade import staged_bot

    with TemporaryDirectory(dir="/var/tmp", prefix="r2c-package.") as stage:
        bot = Path(stage) / "bot"
        write(bot, "da2/sql/growth_011.sql", b"-- reviewed")
        checksum = tree_hash(inventory(bot))
        write(bot, "da2/sql/growth_011.sql", b"-- changed")
        with pytest.raises(ValueError, match="candidate package digest mismatch"):
            staged_bot(tmp_path, bot, checksum)
        assert not (tmp_path / "staged").exists()
        write(bot, "da2/sql/growth_011.sql", b"-- reviewed")
        target = staged_bot(tmp_path, bot, checksum)
        assert tree_hash(inventory(target)) == checksum
        assert not (target / "tests").exists()
        assert (target.parent / "tests/makina/test_native.py").is_file()


def entry(base, name):
    data = (base / name).read_bytes()
    digest = base64.urlsafe_b64encode(sha256(data).digest()).rstrip(b"=").decode()
    return [name, f"sha256={digest}", str(len(data))]


def write(base, name, body):
    path = base / name
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_bytes(body)


@pytest.fixture
def staged(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("builder", ROOT / "maintenance/da2/production/build_artifact.py")
    builder = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(builder)
    source, previous, output = (tmp_path / name for name in ("source", "previous", "output"))
    bot = previous / "bot"
    output.mkdir()

    raw = (ROOT / "pyproject.toml").read_text()
    metadata = tomllib.loads(raw)
    old_version = metadata["project"]["version"]
    write(source, "pyproject.toml", raw.replace(f'version = "{old_version}"', f'version = "{VERSION}"', 1).encode())
    files = {"taiko_bot/__init__.py", "da2/__init__.py", "da2/db.py", "da2/ops/__init__.py"}
    modules = {f"da2/ops/{name}.py" for name in (
        "access", "production", "watch", "growth_upgrade", "growth_permissions", "growth_structure")}
    for name in files | modules:
        write(source, name, (ROOT / name).read_bytes())

    assets = set()
    for package, patterns in metadata["tool"]["setuptools"]["package-data"].items():
        for pattern in patterns:
            for origin in ROOT.joinpath(*package.split(".")).glob(pattern):
                name = origin.relative_to(ROOT).as_posix()
                assets.add(name)
                if origin.is_symlink():
                    write(source, origin.resolve().relative_to(ROOT), origin.read_bytes())
                    (source / name).parent.mkdir(exist_ok=True, parents=True)
                    (source / name).symlink_to(origin.readlink())
                else:
                    write(source, name, origin.read_bytes())

    # The old wheel has all current resource types, but stops at growth_005.
    info = "taiko_bot-99.0.0.dist-info"
    listed = files | (assets - ADDITIONS)
    for name in listed:
        write(bot, name, (source / name).read_bytes())
    app, = (d for d in metadata["project"]["dependencies"] if d.startswith("taiko-application=="))
    router, = (d for d in metadata["project"]["optional-dependencies"]["center"]
               if d.startswith("sakura-command-routing=="))
    for dep in (app, router):
        lib, version = dep.split("==")
        write(bot, f"{lib.replace('-', '_')}-{version}.dist-info/METADATA",
              f"Name: {lib}\nVersion: {version}\n".encode())
    write(bot, f"{info}/METADATA", (
        f'Name: taiko-bot\nVersion: 99.0.0\nRequires-Dist: {app}\nRequires-Dist: {router}; extra == "center"\n'
    ).encode())
    with (bot / info / "RECORD").open("w", newline="") as stream:
        csv.writer(stream, lineterminator="\n").writerows(
            [entry(bot, n) for n in sorted(listed | {f"{info}/METADATA"})] + [[f"{info}/RECORD", "", ""]])

    # This fixture isolates Bot file selection. The local application wheel
    # and its build backend are exercised separately in the offline rehearsal.
    def existing_application(_source, stage):
        pin = app.split("==")[1]
        assert (stage / f"taiko_application-{pin}.dist-info/METADATA").is_file()
        return app

    monkeypatch.setattr(builder, "bundle_application", existing_application)
    return builder, source, previous, output, assets, modules


def test_source_resources_migrations_and_record(staged):
    builder, source, previous, output, assets, modules = staged
    extra = "taiko_bot/makina/presentation/assets/added.png"
    write(source, extra, (source / "taiko_bot/makina/presentation/assets/makina.png").read_bytes())
    unlisted = {"da2/sql/.draft.sql", "da2/ops/maintenance.sh", "taiko_bot/makina/local.json"}
    for name in unlisted:
        write(source, name, b"not a published resource")
    prior = builder.tree_digest(previous / "bot")
    result = builder.build(previous, source, VERSION, output)
    installed = Path(result["artifact"]) / "bot"
    assert set(result["added"]) == ADDITIONS | modules | {extra}
    assert not result["dropped"]
    assert builder.tree_digest(previous / "bot") == prior
    assert not any((installed / name).exists() for name in unlisted)
    info = f"taiko_bot-{VERSION}.dist-info"
    rows = list(csv.reader((installed / info / "RECORD").read_text().splitlines()))
    names = {r[0] for r in rows}
    assert len(names) == len(rows)
    assert (assets | {extra} | modules) <= names
    for row in rows:
        if row[0] == f"{info}/RECORD":
            assert row[1:] == ["", ""]
        else:
            assert row == entry(installed, row[0])
    for name in assets | {extra}:
        assert not (installed / name).is_symlink()
        assert (installed / name).read_bytes() == (source / name).read_bytes()
    check = """
import hashlib, json, pathlib, sys
root = pathlib.Path(sys.argv[1])
sys.path.insert(0, str(root))
from da2.ops import growth_upgrade
assert pathlib.Path(growth_upgrade.__file__).is_relative_to(root)
scripts = growth_upgrade.migration_scripts("growth", growth_upgrade.DDL)
assert len(scripts) == growth_upgrade.GROWTH_RUNTIME_VERSION == 11
print(json.dumps([hashlib.sha256(sql.encode()).hexdigest() for sql in scripts]))
"""
    actual = subprocess.check_output([sys.executable, "-IB", "-c", check, str(installed)], cwd=output)
    sql = ROOT / "da2/sql"
    expected = [(sql / "foundation.sql").read_text().replace("@", "growth"), (sql / "growth.sql").read_text()]
    expected.extend((sql / f"growth_{i:03}.sql").read_text() for i in range(3, 12))
    assert json.loads(actual) == [sha256(body.encode()).hexdigest() for body in expected]


def test_same_digest_is_service_readable_after_a_private_build(staged, tmp_path):
    builder, source, previous, output, _, _ = staged
    module = "taiko_bot/makina/voice_book/__init__.py"
    write(source, module, b"")
    original = previous / "bot/da2/sql/growth.sql"
    original.chmod(0o600)
    executable = previous / "bot/da2/db.py"
    executable.chmod(0o750)
    before = os.umask(0o077)
    try:
        private = builder.build(previous, source, VERSION, output)
        os.umask(0o022)
        public = builder.build(previous, source, VERSION, tmp_path)
    finally:
        os.umask(before)
    assert private["sha256"] == public["sha256"]
    for result in (private, public):
        root = Path(result["artifact"])
        assert (root / "bot" / module).is_file()
        for path in root.rglob("*"):
            expected = 0o755 if path.is_dir() or path == root / "bot/da2/db.py" else 0o644
            assert path.stat().st_mode & 0o7777 == expected
    assert original.stat().st_mode & 0o777 == 0o600
    assert executable.stat().st_mode & 0o777 == 0o750


@pytest.mark.parametrize("fault", ["missing", "outside", "parent", "duplicate", "linked_stage"])
def test_unknown_paths_and_incomplete_artifacts_fail_before_publication(staged, fault):
    builder, source, previous, output, _, _ = staged
    outside = output.parent / "outside"
    outside.write_bytes(b"synthetic")
    if fault == "missing":
        (source / "taiko_bot/makina/rules.v1.json").unlink()
    elif fault == "outside":
        (source / "da2/sql/outside.sql").symlink_to(outside)
    elif fault == "parent":
        manifest = source / "pyproject.toml"
        manifest.write_text(manifest.read_text().replace('"ops/*.sql"', '"../outside"'))
    elif fault == "duplicate":
        with (previous / "bot/taiko_bot-99.0.0.dist-info/RECORD").open("a") as stream:
            stream.write("da2/db.py,,\n")
    elif fault == "linked_stage":
        (previous / "bot/da2/sql/growth_011.sql").symlink_to(outside)
    with pytest.raises(ValueError, match="package data|RECORD|symbolic links"):
        builder.build(previous, source, VERSION, output)
    assert not list(output.iterdir())
    assert outside.read_bytes() == b"synthetic"
