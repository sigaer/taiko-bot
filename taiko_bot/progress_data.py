"""Static progress inputs, including the signed catalog supplements."""
import json
import os


def load(path):
    if "TAIKO_DA2_RUN_ID" in os.environ:
        from da2.catalog import read
        return read(path)
    return json.loads(path.read_text(encoding="utf-8"))


def stamp(path):
    if "TAIKO_DA2_RUN_ID" in os.environ:
        from da2.catalog import stamp as revision
        return revision(path)
    return path.stat().st_mtime_ns if path.exists() else None
