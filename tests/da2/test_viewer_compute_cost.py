"""Viewer computations read and encode only what a request uses."""
from contextlib import contextmanager
import io

import pytest
from PIL import Image

from da2 import catalog
from da2.ops import compute_worker
from da2.slim import catalog as slim_catalog
from taiko_store import PublicationError


class Cursor:
    def __init__(self, results):
        self.results, self.statements, self.rows = list(results), [], []

    def execute(self, statement, args=None):
        self.statements.append(statement)
        self.rows = self.results.pop(0)

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def __iter__(self):
        return iter(self.rows)


def test_merged_and_raw_catalogue_share_one_read_per_release(monkeypatch):
    revisions, reads = ["r1"], []

    @contextmanager
    def session(*_, **__):
        yield Cursor([[(revisions[0],)]])

    def rows(cursor):
        reads.append(revisions[0])
        return [f"merged-{revisions[0]}"], [f"raw-{revisions[0]}"]

    monkeypatch.setattr(catalog, "session", session)
    monkeypatch.setattr(slim_catalog, "catalogue_rows", rows)
    monkeypatch.setattr(catalog, "_slim_pair", None)
    catalog._slim_read.cache_clear()
    try:
        merged, raw = catalog.SLIM_NAMES
        assert catalog._slim_read("run", merged, "d1") == ["merged-r1"]
        assert catalog._slim_read("run", raw, "d1") == ["raw-r1"]
        assert reads == ["r1"]
        revisions[0] = "r2"
        assert catalog._slim_read("run", raw, "d2") == ["raw-r2"]
        assert catalog._slim_read("run", merged, "d2") == ["merged-r2"]
        assert reads == ["r1", "r2"]
    finally:
        catalog._slim_read.cache_clear()


def test_catalogue_rows_decode_extra_text_like_the_json_typecaster():
    cursor = Cursor([
        [(1, "曲", None, '{"genre": "pop", "big": 12345678901234567890}'), (2, "B", "b", None), (3, "C", "", "null")],
        [(10, 1, 4, "single", 10, 765, None, '{"source_stars": 9, "max_combo": 765}'),
         (11, 1, 5, "single", 10, 999, None, '{"catalog_active": false}'),
         (12, 2, 4, "single", 8, 300, None, None)],
        [("legacy", "7", 1)],
    ])
    merged, raw = slim_catalog.catalogue_rows(cursor)
    assert all("extra::text" in statement for statement in cursor.statements[:2])
    first = merged[0]
    assert (first["genre"], first["big"], first["song_name"], first["song_name_jp"]) == ("pop", 12345678901234567890, "曲", "")
    assert (first["level_4"], first["level_5"], first["legacy_ids"]) == (10, "-", [7])
    assert first["max_combo"] == ["-", "-", "-", 765, "-"]
    assert raw[0]["level_4"] == 9
    assert [row["id"] for row in merged] == [1, 2, 3]
    assert merged[1]["max_combo"][3] == 300 and merged[2]["level_4"] == "-"


class View:
    def __init__(self, manifest, failures=()):
        self.manifest, self.failures, self.read = manifest, dict(failures), []

    def decoded(self, key):
        self.read.append(key)
        if key in self.failures:
            raise self.failures[key]
        return {"dojo": key}


def test_dani_history_is_read_only_when_an_entry_is_reached():
    from taiko_bot.offline.viewer import _HistoryEntry
    view = View({"files": {}}, {"history/bad.json": ValueError("malformed")})
    entries = [_HistoryEntry(view, name) for name in ("a.json", "bad.json", "c.json")]
    assert view.read == [] and [entry["fileName"] for entry in entries] == ["a.json", "bad.json", "c.json"]
    assert entries[2]["payload"] == {"dojo": "history/c.json"}
    assert entries[2]["payload"] == {"dojo": "history/c.json"}
    assert entries[1]["payload"] is None
    assert view.read == ["history/c.json", "history/bad.json"]
    with pytest.raises(KeyError):
        entries[0]["other"]


def test_dani_history_keeps_canonical_and_legacy_read_failures_apart():
    from taiko_bot.offline.viewer import _HistoryEntry
    failure = {"history/lost.json": OSError("gone")}
    assert _HistoryEntry(View(None, failure), "lost.json")["payload"] is None
    with pytest.raises(PublicationError):
        _HistoryEntry(View({"files": {}}, failure), "lost.json")["payload"]


def test_transcoded_images_skip_png_compression_without_changing_pixels(monkeypatch):
    image = Image.effect_noise((64, 64), 40).convert("RGB")
    encoder, calls = Image.Image.save, []

    def spy(self, fp, format=None, **params):
        calls.append((format, params))
        return encoder(self, fp, format, **params)

    monkeypatch.setattr(Image.Image, "save", spy)
    png, jpeg = io.BytesIO(), io.BytesIO()
    with compute_worker._fast_png():
        image.save(png, format="PNG", optimize=True)
        image.save(jpeg, format="JPEG", quality=85, optimize=True)
    assert calls == [("PNG", {"compress_level": 1}), ("JPEG", {"quality": 85, "optimize": True})]
    assert Image.open(io.BytesIO(png.getvalue())).tobytes() == image.tobytes()
    with pytest.raises(RuntimeError):
        with compute_worker._fast_png():
            raise RuntimeError("render failed")
    assert Image.Image.save is spy, "the encoder is restored after a failed render too"
