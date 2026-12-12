"""A compatibility writer must not be able to damage committed scores."""
import pytest

from taiko_store.publication import PublicationStore


def test_overwriting_current_preserves_committed_bytes_and_history(tmp_path):
    store = PublicationStore(tmp_path, "1234")
    current = tmp_path / "1234data.json"
    original = b'{"songs":[]}'
    with store.exclusive():
        store.commit({"current": original, "history/data_first.json": original})
    current.write_bytes(b'{"songs":[1]}')
    with store.exclusive():
        assert store.reader().current_raw() == original
        assert store.reader().history_raw("data_first.json") == original
        store.restore_projections()
        assert current.read_bytes() == original
    current.write_bytes(b"broken")
    with store.shared():
        assert store.reader().current_raw() == original


def test_rollback_replaces_existing_current_hardlink(tmp_path):
    store = PublicationStore(tmp_path, "1234")
    current = tmp_path / "1234data.json"
    with store.exclusive():
        head = store.commit({"current": b"old"})
        obj = store.objects / head["files"]["current"]["sha256"]
        current.unlink()
        current.hardlink_to(obj)

        def fail(point):
            if point == "projections-durable":
                raise OSError("interrupted")

        store.fault = fail
        with pytest.raises(OSError, match="interrupted"):
            store.commit({"current": b"new"})
        assert current.read_bytes() == b"old"
        assert not current.samefile(obj)
        assert store.reader().manifest == head
