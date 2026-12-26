"""Prepare the temporary v5 application fallback in a fresh, private staging area.

This never installs packages, touches units or changes release.json. Regenerate
and exercise the fallback again whenever either pinned source changes.
"""
import argparse
import ast
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import stat
import subprocess
import zipfile

ROOT = Path(__file__).resolve().parents[2]
BASE = "7aa8c76a33b20995c3b304ce87889216bb20e83f"
FIX = "fa513ce997fba990e2dab9fba132f9ba62b91308"
STORAGE_FIX = "643470c1e1b001611dde5016fd576c2d5b8d95ff"
NATIVE = "taiko_bot/makina/native.py"
EVIDENCE = "taiko_bot/makina/evidence.py"
SHEET = "taiko_bot/portfolio/sheet_image.py"
ADAPTER = "taiko_bot/runtime/player/makina.py"
IDENTITY = "taiko_bot/makina/request_identity.py"
GUARD = Path(__file__).with_name("rollback")
DELTA = "taiko_store/score_delta.py"
ADDITIONS = frozenset({IDENTITY, DELTA})
SLIM = ("da2/slim/repository.py", "da2/slim/score.py", "da2/runtime_score.py", DELTA,
        "taiko_bot/runtime/player/center/hiroba/observation.py",
        "taiko_bot/runtime/player/center/userdata_storage.py", "taiko_bot/services/sync_dispatch_server.py")
ARCHIVE = "makina-rollback.zip"
STATEMENT = "makina-rollback.json"


def git(ref, path):
    return subprocess.check_output(["git", "show", f"{ref}:{path}"], cwd=ROOT, timeout=30)


def digest(data):
    return sha256(data).hexdigest()


def native():
    old = git(BASE, NATIVE)
    if digest(old) != "ad80852d9984af9279072cf08d97d8094c488ad4af1fbc317013086e217a83b7":
        raise ValueError("unexpected original native reader")
    source = old.decode()
    current = git(STORAGE_FIX, NATIVE).decode()
    end = "def _chart_proofs("
    changes = current[current.index("def _legacy_identities("):current.index(end)]
    if [f.name for f in ast.parse(changes).body] != [
            "_legacy_identities", "_object_signature", "_chart_identities", "_scores"]:
        raise ValueError("unexpected dependencies in native reader")
    # v5 consumes three values. The newer fourth value is a request-local
    # projection shortcut, unused by the original reader.
    result = "return normalize_score_payload(raw, aliases), duplicates, raw_chart_ids"
    if changes.count(result + ", raw\n") != 1:
        raise ValueError("unexpected score reader result")
    changes = changes.replace(result + ", raw\n", result + "\n")
    source = source[:source.index("def _object_signature(")] + changes + source[source.index(end):]
    # The old evaluator predates partial-current evidence. Fail closed for the
    # entire old command until a full receipt can support normal settlement.
    guard = '    if view.manifest.get("partialCurrent"):\n        raise NativeReadError("unavailable")\n'
    mark = '    count("score_objects")\n'
    lock = '                stack.enter_context(store.shared())\n'
    if source.count(mark) != 1 or source.count(lock) != 1:
        raise ValueError("native reader layout changed")
    source = source.replace(mark, guard + mark)
    return source.replace(lock, '                if store.repository is not None:\n'
                                '                    store.repository.current_only = True\n' + lock).encode()


def sheet():
    text = git(BASE, SHEET).decode()
    for original, replacement in (
        ("推荐歌曲 · 结算", "推荐歌曲 · 进度"),
        ("本轮暂无完成或新进展", "维护期间暂不展示结算结果"),
        ("结算已完成，接下来是新的推荐", "真希奈维护中，奖励恢复后核对"),
        ("发送「推荐歌曲 换一批」结算已达成目标并换歌", "维护中 · 换歌请发送「推荐歌曲 换一批」"),
        ("else '换歌请发送「推荐歌曲 换一批」'", "else '维护中 · 换歌请发送「推荐歌曲 换一批」'"),
    ):
        if text.count(original) != 1:
            raise ValueError("unexpected recommendation footer")
        text = text.replace(original, replacement)
    return text.encode()


def adapter():
    text = git(BASE, ADAPTER).decode()
    for original, replacement in (
        ("from taiko_bot.makina.service import handle_text",
         "from taiko_bot.makina.service import handle_text\nfrom taiko_bot.makina.request_identity import platform_key"),
        ("send_rendered=send_rendered)", "send_rendered=send_rendered, request_key=platform_key(event, actor, text))"),
    ):
        if text.count(original) != 1:
            raise ValueError("unexpected old message entry")
        text = text.replace(original, replacement)
    return text.encode()


def patch():
    # Writers continue to accept score submissions while settlement is
    # suspended. They must preserve aliases and full/partial distinctions.
    files = {name: git(STORAGE_FIX, name) for name in SLIM}
    files[NATIVE] = native()
    files[EVIDENCE] = git(FIX, EVIDENCE)
    files[SHEET] = sheet()
    files[ADAPTER] = adapter()
    files[IDENTITY] = (ROOT / IDENTITY).read_bytes()
    for name in ("engine.py", "service.py", "held_progress.py"):
        files["taiko_bot/makina/" + name] = (GUARD / name).read_bytes()
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        for name, data in sorted(files.items()):
            compile(data, name, "exec")
            info = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            info.external_attr = 0o100644 << 16
            archive.writestr(info, data)
    return files, stream.getvalue()


def inventory(root):
    if not root.is_dir() or root.is_symlink():
        raise ValueError("expected a package directory")
    hashes = {}
    for path in root.rglob("*"):
        if path.is_symlink() or not (path.is_file() or path.is_dir()):
            raise ValueError("invalid package entry")
        if path.is_file():
            name = path.relative_to(root).as_posix()
            if any(c in name for c in "\\\n\r"):
                raise ValueError("invalid package filename")
            hashes[name] = digest(path.read_bytes())
    return hashes


def tree_hash(hashes):
    # publish.verify(base, ['.'], digest), GNU sha256sum format and C ordering.
    return digest(b"".join(f"{hashes[name]}  ./{name}\n".encode() for name in sorted(hashes)))


def describe(hashes, files, blob):
    base = json.loads(git(BASE, "maintenance/da2/production/release.json"))["bot"]
    before = {name: digest(git(BASE, name)) for name in files if name not in ADDITIONS}
    initial = {name: value for name, value in hashes.items() if name not in ADDITIONS}
    if not before.keys() <= initial.keys() or tree_hash(initial | before) != base["sha256"]:
        raise ValueError("wrong original application")
    after = {name: digest(data) for name, data in files.items()}
    return dict(base=BASE, fix=FIX, storage_fix=STORAGE_FIX, original=base, before=before, after=after,
                archive=digest(blob),
                bot=dict(version=base["version"], sha256=tree_hash(hashes | after)))


def verify(root):
    if (root.is_symlink() or root.stat().st_uid != os.getuid() or root.stat().st_mode & 0o077
            or {p.name for p in root.iterdir()} != {ARCHIVE, STATEMENT, "bot"}
            or any(p.is_symlink() for p in root.iterdir())):
        raise ValueError("expected a private, local staging directory")
    files, blob = patch()
    if (root / ARCHIVE).read_bytes() != blob:
        raise ValueError("incorrect overlay")
    bot = root / "bot"
    hashes = inventory(bot)
    # The outer staging directory stays private. Only bot/ moves into the
    # read-only service path, so every component there must be traversable.
    for path in (bot, *bot.rglob("*")):
        mode = stat.S_IMODE(path.stat().st_mode)
        if mode not in ((0o755,) if path.is_dir() else (0o644, 0o755)):
            raise ValueError("unexpected guarded program permissions")
    meta = describe(hashes, files, blob)
    if tree_hash(hashes) != meta["bot"]["sha256"] or json.loads((root / STATEMENT).read_text()) != meta:
        raise ValueError("incorrect application staging digest")
    return meta


def build(installed, output, stage=False):
    parent = output.parent.resolve(strict=True)
    if (not parent.is_relative_to("/var/tmp") or parent.stat().st_uid != os.getuid()
            or parent.stat().st_mode & 0o077 or output.name in ("", ".", "..")):
        raise ValueError("use a fresh subdirectory of a private directory in /var/tmp")
    output = parent / output.name
    installed = installed.resolve(strict=True)
    if installed.name != "bot" or not (installed / "taiko_bot-0.51.1.dist-info/METADATA").is_file():
        raise ValueError("expected the verified original 0.51.1 application")
    if output.is_relative_to(installed):
        raise ValueError("staging must be separate from the old application")
    files, blob = patch()
    hashes = inventory(installed)
    meta = describe(hashes, files, blob)
    if tree_hash(hashes) != meta["original"]["sha256"]:
        raise ValueError("original package digest mismatch")
    output.mkdir(mode=0o700)
    (output / ARCHIVE).write_bytes(blob)
    (output / STATEMENT).write_text(json.dumps(meta, indent=2, sort_keys=True) + "\n")
    if stage:
        for name in hashes.keys() | files.keys():
            path = output / "bot" / name
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_bytes(files[name] if name in files else (installed / name).read_bytes())
            executable = name in hashes and (installed / name).stat().st_mode & 0o111
            path.chmod(0o755 if executable else 0o644)
        for folder in (output / "bot", *(output / "bot").rglob("*")):
            if folder.is_dir():
                folder.chmod(0o755)
        verify(output)
    if inventory(installed) != hashes:
        raise ValueError("original package changed")
    return meta


def main():
    parser = argparse.ArgumentParser(allow_abbrev=False, description=__doc__)
    parser.add_argument("--installed", type=Path, required=True, help="read-only, verified 0.51.1 bot tree")
    parser.add_argument("--output", type=Path, required=True, help="new directory under a private /var/tmp path")
    parser.add_argument("--stage", action="store_true", help="also materialize the private, local-only bot/ tree")
    args = parser.parse_args()
    meta = build(args.installed, args.output, args.stage)
    print("Original and overlay verified", meta["original"]["sha256"], meta["archive"])
    print("Guarded application", meta["bot"]["sha256"])


if __name__ == "__main__":
    main()
