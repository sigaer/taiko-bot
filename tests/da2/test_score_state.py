"""One lease rebuilds the manifest only after its rows change."""
import json

import pytest

from tests.da2.test_runtime_score import ID, example, isolated  # noqa: F401

pytestmark = pytest.mark.usefixtures("score_contracts")
SOURCE = "2" + ID[1:]


def raw(value):
    return json.dumps(example(value)).encode()


def test_manifest_is_reused_until_a_write(isolated, monkeypatch):
    from da2.slim import repository as slim
    from taiko_store import PublicationStore

    built = []
    original = slim.state

    def tracked(*args, **kwargs):
        assert kwargs.get("include_history", True)
        built.append(1)
        return original(*args, **kwargs)

    monkeypatch.setattr(slim, "state", tracked)
    name = "history/data_20261214_111111_000001.json"
    with PublicationStore(isolated, SOURCE).exclusive() as store:
        store.commit({"current": raw(500), name: raw(500)})
        first = store.view()
        built.clear()
        document = store.reader().document()
        document["songs"].clear()  # a caller owns what it receives
        assert store.view() == first and not built
        assert store.reader().document()["songs"][0]["high_score"] == 500
        assert json.loads(store.reader().history_raw(name.split("/")[1]))["songs"][0]["high_score"] == 500
        store.commit({"current": raw(600)})
        assert store.view()["sequence"] == first["sequence"] + 1
        assert store.reader().document()["songs"][0]["high_score"] == 600
        assert name in store.view()["files"]
        store.commit({name: None})
        assert name not in store.view()["files"]


def test_state_token_follows_a_change_from_elsewhere(isolated):
    from da2.runtime import session
    from da2.slim import repository as slim
    from taiko_store import PublicationStore

    with PublicationStore(isolated, SOURCE).exclusive() as store:
        store.commit({"current": raw(700)})
    with session("score", readonly=True) as cur:
        before = slim.state_token(cur, SOURCE)
        assert slim.state_token(cur, SOURCE) == before
    with PublicationStore(isolated, SOURCE).exclusive() as store:
        store.commit({"current": raw(701)})
    with session("score", readonly=True) as cur:
        assert slim.state_token(cur, SOURCE) != before


def test_history_leaves_out_current_documents(isolated):
    from da2.runtime import session
    from da2.slim import repository as slim
    from taiko_store import PublicationStore

    names = [f"history/data_2026121{day}_111111_000001.json" for day in range(3)]
    with PublicationStore(isolated, SOURCE).exclusive() as store:
        for index, name in enumerate(names):
            store.commit({"current": raw(800 + index), name: raw(800 + index)})
        assert {key for key in store.view()["files"]} >= {"current", *names}
    with session("score", readonly=True) as cur:
        assert set(names) <= set(slim._history_manifest(cur, SOURCE))
