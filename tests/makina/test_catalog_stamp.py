"""The adapter asks for a stamp every second; songs are rendered once per release."""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path


class Cursor:
    revision = "r1"

    def execute(self, sql, args=None):
        self.rows = [(self.revision,)] if "catalog.release" in sql else []

    def fetchone(self):
        return self.rows[0]

    def __iter__(self):
        return iter(self.rows)


def test_songs_are_rendered_once_per_revision(monkeypatch):
    from da2.slim import catalog as slim

    path = Path(__file__).resolve().parents[2] / "maintenance/da2/production/makina/catalog.py"
    spec = spec_from_file_location("makina_catalog", path)
    catalog = module_from_spec(spec)
    spec.loader.exec_module(catalog)
    rows, calls = [{"id": 1}], []
    monkeypatch.setattr(slim, "catalogue_rows", lambda cur: (calls.append(1) or list(rows), []))
    cur, names = Cursor(), ["song_data.json"]
    first = catalog.snapshot(cur, "run", names, False)
    assert catalog.snapshot(cur, "run", names, False) == first and len(calls) == 1
    (name, digest, size, body), = catalog.snapshot(cur, "run", names, True)
    assert (name, digest, size) == first[0] and len(body) == size
    rows.append({"id": 2})
    cur.revision = "r2"
    changed = catalog.snapshot(cur, "run", names, False)
    assert changed != first and catalog.snapshot(cur, "run", names, False) == changed and len(calls) == 3
