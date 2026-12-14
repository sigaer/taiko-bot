"""Read-only Publication inventory. No store construction, repair, adoption or locks."""

from dataclasses import dataclass
from hashlib import sha256
import os
from pathlib import Path
import re
import stat

import orjson


def _identity(value):
    # Legacy source keys include non-ASCII names outside Publication syntax.
    if not re.fullmatch(r"[\w-]+", value):
        raise ValueError("invalid source key")
    return value


@dataclass(frozen=True)
class Material:
    raw: bytes
    digest: str
    mtime: int
    ctime: int


def read(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as f:
        before = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode) or before.st_size > 64 * 1024**2:
            raise ValueError("unsafe input")
        data = f.read(before.st_size + 1)
        after = os.fstat(fd)
        if before.st_ctime_ns != after.st_ctime_ns or len(data) != before.st_size:
            raise ValueError("unstable input")
        return Material(data, sha256(data).hexdigest(), before.st_mtime_ns, before.st_ctime_ns)


def children(path):
    if path.is_symlink():
        raise ValueError("directory symlink")
    if path.exists():
        for p in sorted(path.iterdir()):
            if p.is_symlink():
                raise ValueError("unexpected symlink")
            yield p


def sources(root):
    ids = set()
    for p in children(root):
        if p.name.startswith("."):
            continue
        if p.is_dir():
            ids.add(_identity(p.name))
        elif p.name.endswith("data.json"):
            ids.add(_identity(p.name[:-9]))
    for p in children(root / ".taiko-publications"):
        if p.is_dir():
            ids.add(_identity(p.name))
    return sorted(ids)


def deleted(root):
    for folder in children(root / ".manual_deleted"):
        if not folder.is_dir():
            raise ValueError("unknown deletion record")
        files = {}

        def collect(base):
            for item in children(base):
                if item.is_dir():
                    collect(item)
                else:
                    files[str(item.relative_to(folder))] = read(item)

        collect(folder)
        yield folder.name, files


def inventory(root, sid):
    base = root / ".taiko-publications" / _identity(sid)
    if base.is_symlink() or (base / "pending.json").exists():
        raise ValueError("unsafe or pending publication")
    paths = {}
    for name in ("commits", "objects"):
        for p in children(base / name):
            paths[name + "/" + p.name] = p
    for p in children(root / sid):
        if p.name.startswith("data_") and p.name.endswith(".json"):
            paths["history/" + p.name] = p
    for key, p in [("current", root / (sid + "data.json")), ("head", base / "committed.json")]:
        if p.exists() or p.is_symlink():
            paths[key] = p
    return {k: (p, p.lstat().st_ino, p.lstat().st_mtime_ns, p.lstat().st_ctime_ns) for k, p in paths.items()}


class Snapshot:
    def __init__(self, root: Path, sid: str):
        self.sid = sid
        before = inventory(root, sid)
        self.files = {k: read(v[0]) for k, v in before.items()}
        if before != inventory(root, sid):
            raise ValueError("source changed")
        self.projection = {k: v for k, v in self.files.items() if k == "current" or k.startswith("history/")}
        self.commits = {}
        self.head = None
        self.gaps = []
        self.tombstones = []
        referenced = set()
        objects = {}
        for key, material in self.files.items():
            if key.startswith("objects/"):
                if key != "objects/" + material.digest:
                    raise ValueError("object hash")
                objects[material.digest] = material
            elif key.startswith("commits/"):
                doc = orjson.loads(material.raw)
                if key != "commits/" + doc["commitId"] + ".json":
                    raise ValueError("commit id")
                self.commits[doc["commitId"]] = doc
        if "head" in self.files:
            doc = orjson.loads(self.files["head"].raw)
            self.head = doc["commitId"]
            if not self.head or doc != self.commits.get(self.head):
                raise ValueError("head mismatch")
        for cid, doc in self.commits.items():
            if doc["schema"] != 1 or doc["identity"] != sid or not re.fullmatch("[a-f0-9]{32}", cid):
                raise ValueError("invalid manifest")
            parent = doc.get("previousCommitId")
            if parent in self.commits:
                previous = self.commits[parent]
                if previous["sequence"] + 1 != doc["sequence"]:
                    raise ValueError("parent order")
                self.tombstones.extend(
                    (cid, k) for k in sorted(previous["files"].keys() - doc["files"].keys())
                )
            elif parent is not None:
                self.gaps.append(("missing_parent", cid, parent))
            for key, ref in doc["files"].items():
                if key != "current" and not re.fullmatch(r"history/data_[^/\\\x00]+\.json", key):
                    raise ValueError("invalid projection")
                obj = objects[ref["sha256"]]
                if len(obj.raw) != ref["bytes"]:
                    raise ValueError("object size")
                referenced.add(obj.digest)
        for digest in sorted(objects.keys() - referenced):
            self.gaps.append(("orphan_object", digest, str(len(objects[digest].raw))))
        cursor = self.head
        reached = set()
        while cursor in self.commits:
            reached.add(cursor)
            cursor = self.commits[cursor].get("previousCommitId")
        for cid in sorted(self.commits.keys() - reached):
            self.gaps.append(("detached_commit", cid, None))
        if self.head:
            expected = {k: v["sha256"] for k, v in self.commits[self.head]["files"].items()}
            if expected != {k: v.digest for k, v in self.projection.items()}:
                self.gaps.append(("projection_drift", self.head, None))
        elif "current" in self.projection:
            self.gaps.append(("legacy_current", "current", None))
        if "current" not in self.view(self.head):
            self.gaps.append(("absent_current", "current", None))

    def view(self, cid):
        if cid is None:
            return self.projection
        return {k: self.files["objects/" + ref["sha256"]] for k, ref in self.commits[cid]["files"].items()}

    def times(self, cid, key):
        doc = self.commits.get(cid, {})
        f = self.files["objects/" + doc["files"][key]["sha256"]] if cid else self.files[key]
        return tuple(
            round(doc[field][key] * 1e9) if key in doc.get(field, {}) else fallback
            for field, fallback in [("fileMtimes", f.mtime), ("fileCtimes", f.ctime)]
        )
