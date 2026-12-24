"""Build the next Bot artifact from the installed one and a source tree.

The production artifact is ``/opt/taiko-da2/bot-VERSION-DIGEST10/bot``: the
installed ``taiko_bot`` wheel next to the packages it runs with. Replace the
Bot files from source and bundle the pinned local taiko-application wheel
so that a release and its rollback each load their own command handlers.
When the center router pin changes, provide its built wheel via
``--routing-wheel``. Other packages in the tree are carried over byte for byte.

A source file belongs to the wheel if the previous RECORD lists it, or if it
is a new ``*.py`` inside one of the wheel's packages.  A listed file that the
source no longer has is dropped.

    python3 -IB build_artifact.py --previous /opt/taiko-da2/bot-0.48.5-ae425320d8 \\
        --source /path/to/exported/commit --version 0.48.6 --output /opt/taiko-da2

Prints the artifact directory and the SHA-256 that ``release.json`` and
``publish.py`` verify.  Nothing is installed or started.
"""

import argparse
import base64
import csv
import hashlib
import io
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path
from zipfile import ZipFile


def tree_digest(root):
    command = ["bash", "-euo", "pipefail", "-c",
               'find . -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum | sha256sum']
    return subprocess.check_output(command, cwd=root).decode().split()[0]


def record_entry(root, relative):
    data = (root / relative).read_bytes()
    digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
    return [relative, "sha256=" + digest, str(len(data))]


def bundle_application(source, bot):
    project = source / "packages/taiko-application"
    version = tomllib.loads((project / "pyproject.toml").read_text())["project"]["version"]
    pin = f"taiko-application=={version}"
    if pin not in tomllib.loads((source / "pyproject.toml").read_text())["project"]["dependencies"]:
        raise ValueError("Bot dependency does not match the local taiko-application version")

    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        # Build outside the checkout so stale build outputs cannot enter the wheel.
        shutil.copytree(project / "src/taiko_application", work / "src/taiko_application",
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        for name in ("pyproject.toml", "README.md"):
            shutil.copyfile(project / name, work / name)
        subprocess.run([sys.executable, "-I", "-m", "pip", "wheel", "--no-index",
                        "--no-build-isolation", "--no-deps", "--no-cache-dir", "--quiet", "."],
                       cwd=work, check=True)
        wheel, = work.glob(f"taiko_application-{version}-*.whl")
        if (bot / "taiko_application").exists():
            shutil.rmtree(bot / "taiko_application")
        for info in bot.glob("taiko_application-*.dist-info"):
            shutil.rmtree(info)
        with ZipFile(wheel) as archive:
            archive.extractall(bot)
    return pin


def bundle_router(source, bot, wheel):
    project = tomllib.loads((source / "pyproject.toml").read_text())["project"]
    pin, = (dep for dep in project["optional-dependencies"]["center"]
            if dep.startswith("sakura-command-routing=="))
    version = pin.split("==")[1]
    info = f"sakura_command_routing-{version}.dist-info"
    if wheel is None:
        if not (bot / info / "METADATA").is_file():
            raise ValueError(f"provide --routing-wheel for {pin}")
        return pin
    with ZipFile(wheel) as archive:
        if (f"{info}/METADATA" not in archive.namelist()
                or "sakura_command_routing/__init__.py" not in archive.namelist()
                or any(not path.startswith(("sakura_command_routing/", info + "/"))
                       for path in archive.namelist())):
            raise ValueError(f"expected a pure Python wheel for {pin}")
        for old in bot.glob("sakura_command_routing-*.dist-info"):
            shutil.rmtree(old)
        shutil.rmtree(bot / "sakura_command_routing")
        archive.extractall(bot)
    return pin


def build(previous, source, version, output, routing_wheel=None):
    previous, source, output = (Path(item).resolve(strict=True) for item in (previous, source, output))
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
        raise ValueError("invalid version")
    declared = re.search(r'^version = "([^"]+)"$', (source / "pyproject.toml").read_text(), re.M)
    if declared is None or declared.group(1) != version:
        raise ValueError("source pyproject.toml does not declare this version")
    old_info, = (previous / "bot").glob("taiko_bot-*.dist-info")
    old_version = old_info.name[len("taiko_bot-"):-len(".dist-info")]
    if old_version == version:
        raise ValueError("the previous artifact already has this version")
    rows = list(csv.reader((old_info / "RECORD").read_text().splitlines()))
    listed = [row[0] for row in rows if not row[0].startswith(old_info.name + "/")]
    packages = sorted({name.split("/", 1)[0] for name in listed if "/" in name})

    stage = Path(tempfile.mkdtemp(prefix=".bot-build-", dir=output))
    try:
        bot = stage / "bot"
        shutil.copytree(previous / "bot", bot, symlinks=True)
        if any(bot.rglob("__pycache__")):
            raise ValueError("the previous artifact holds compiled files")
        changed, dropped, added = [], [], []
        for name in listed:
            origin = source / name
            if not origin.is_file():
                (bot / name).unlink()
                dropped.append(name)
            elif origin.read_bytes() != (bot / name).read_bytes():
                shutil.copyfile(origin, bot / name)
                changed.append(name)
        known = set(listed)
        for package in packages:
            for origin in sorted((source / package).rglob("*.py")):
                name = origin.relative_to(source).as_posix()
                if name in known or not (origin.parent / "__init__.py").is_file():
                    continue
                target = bot / name
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(origin, target)
                target.chmod(0o644)
                added.append(name)

        info = bot / f"taiko_bot-{version}.dist-info"
        (bot / old_info.name).rename(info)
        metadata = info / "METADATA"
        text, count = re.subn(r"^Version: .*$", "Version: " + version, metadata.read_text(),
                              count=1, flags=re.M)
        if count != 1:
            raise ValueError("METADATA has no Version")
        pin = bundle_application(source, bot)
        text, count = re.subn(r"^Requires-Dist: taiko-application==.*$", "Requires-Dist: " + pin,
                              text, flags=re.M)
        if count != 1:
            raise ValueError("METADATA must pin taiko-application once")
        router = bundle_router(source, bot, routing_wheel)
        text, count = re.subn(r"^Requires-Dist: sakura-command-routing==[^;\n]+",
                              "Requires-Dist: " + router, text, flags=re.M)
        if count != 1:
            raise ValueError("METADATA must pin sakura-command-routing once")
        metadata.write_text(text)
        # Keep the installer's row order, so an unchanged source reproduces the
        # previous artifact byte for byte; a new file goes where it sorts.
        names = [info.name + row[0][len(old_info.name):] if row[0].startswith(old_info.name + "/")
                 else row[0] for row in rows if row[0] not in dropped]
        for name in added:
            position = next((index for index, other in enumerate(names)
                             if not other.startswith(info.name + "/") and other > name),
                            next(index for index, other in enumerate(names)
                                 if other.startswith(info.name + "/")))
            names.insert(position, name)
        body = io.StringIO()
        writer = csv.writer(body, lineterminator="\n")
        for name in names:
            if name == info.name + "/RECORD":
                writer.writerow([name, "", ""])
            else:
                writer.writerow(record_entry(bot, name))
        (info / "RECORD").write_text(body.getvalue())

        digest = tree_digest(bot)
        target = output / f"bot-{version}-{digest[:10]}"
        if target.exists():
            raise ValueError(f"{target} already exists")
        stage.chmod(0o755)
        stage.rename(target)
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True)
        raise
    return {"artifact": str(target), "sha256": digest, "changed": changed,
            "added": added, "dropped": dropped}


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--previous", required=True, help="installed artifact directory")
    parser.add_argument("--source", required=True, help="exported source tree of the release commit")
    parser.add_argument("--version", required=True)
    parser.add_argument("--output", required=True, help="directory that receives bot-VERSION-DIGEST10")
    parser.add_argument("--routing-wheel", type=Path, help="replacement shared command routing wheel")
    args = parser.parse_args()
    result = build(args.previous, args.source, args.version, args.output, args.routing_wheel)
    for key in ("changed", "added", "dropped"):
        for name in result[key]:
            print(key, name)
    print(result["artifact"])
    print(result["sha256"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
