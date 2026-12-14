"""Verify and publish only the public recommendation inputs bound to the frozen revision."""

from pathlib import Path
from hashlib import sha256
import json

from da2 import compute
from wave3 import RUN, require


def run(conn, apply):
    from collect import ROOTS

    base = ROOTS["Portfolio"]
    config = base / "inputs/catalog.json"
    files = {config: "document", base / "catalog-material.jsonl.gz": "index"}
    settings = json.loads(config.read_bytes())
    require(set(settings) == {"rhythm", "structureIndex"})
    require(list(config.parent.glob("*.json")) == [config])
    for field, kind in [("rhythm", "document"), ("structureIndex", "index")]:
        path = Path(settings[field])
        require(path.parent == base.parent / "节奏制品-0.45.0")
        files[path] = kind
    for path, kind in files.items():
        expected = Path("/etc/taiko-portfolio/bot-inputs/catalog.json") if path == config else path
        require(path.resolve(strict=True) == expected and path.is_file())
        raw = path.read_bytes()
        data, rows = compute._decode(kind, raw)
        print(path.name, len(rows), sha256(data).hexdigest())
        del data, rows
        if apply:
            compute.seed(conn, RUN, {path: (kind, raw)})
            require(raw == path.read_bytes())
