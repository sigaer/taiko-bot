"""Synthetic score inputs only; no credentials, catalog, or runtime stores."""

from hashlib import sha256
import json
import os

import pytest

from da2.score import COLUMNS, restore_document, score_rows
from da2.snapshot import Snapshot
from taiko_store.publication import PublicationStore


def encode(payload):
    return json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()


def restore(rows, digest):
    def matching(table):
        return [row for row in reversed(rows[table]) if row[1] == digest]

    return restore_document(matching("chart_score"), matching("field_value"))


def test_publication_observations_keep_references_and_tombstones(tmp_path):
    store = PublicationStore(tmp_path, "qa")
    payload = {
        "_meta": {
            "source": "merged-bind",
            "sourceAccount": "0008",
            "full": True,
            "merge_topology": ["0008", "0009"],
            "ts": "20261212_123456_789012",
        },
        "profile": {"mydon_name": "合成🐱", "gameCostume": {"title": "a/b~c"}},
        "songs": [
            {
                "song_no": 13,
                "level": 4,
                "high_score": 0,
                "clear_cnt": None,
                "other": {"l": [False, 1, 1.25, "2", [], {}, None]},
            },
            {"song_no": "13", "level": 4, "high_score": 10},
            {"song_no": "0013", "level": 4, "stage_cnt": 99},
        ],
        "achievement": {"ary_crown_count": [1, 2, 3]},
        "dojo": {"~foo/": {"": 2**64}},
    }
    body = encode(payload)
    name = "history/data_20261212_123456_789012.json"
    with store.exclusive():
        first = store.commit({"current": body, name: body})
        second = store.commit({"current": None})
        third = store.commit({name: None})
        orphan = store.stage(b"unused")
    snap = Snapshot(tmp_path, "qa")
    rows = score_rows(snap)
    assert rows == score_rows(snap)
    assert all(len(row) == len(COLUMNS[k]) for k in rows for row in rows[k])
    digest = sha256(body).hexdigest()
    assert rows["head"] == [("qa", third["commitId"], third["sequence"])]
    assert rows["source"] == [("qa", "managed", False)]
    assert [v[1:4] for v in rows["observation"]] == [
        (first["commitId"], 0, "current"),
        (first["commitId"], 1, name),
        (second["commitId"], 1, name),
    ]
    assert all(v[-5:-2] == ("full", "merged-bind", "0008") for v in rows["observation"])
    assert all(v[-1] == "2026-12-12T12:34:56.789012" for v in rows["observation"])
    assert {t[1:] for t in rows["tombstone"]} == {(second["commitId"], "current"), (third["commitId"], name)}
    assert rows["merge_input"] == [("qa", digest, 0, "0008"), ("qa", digest, 1, "0009")]
    assert len(rows["chart_score"]) == 3
    assert sum(r[1] == digest for r in rows["raw_record"]) == 1
    assert ("qa", "orphan_object", orphan["sha256"], "6") in rows["source_gap"]
    assert all(v[4] != orphan["sha256"] for v in rows["observation"])
    assert encode(restore(rows, digest)) == body


def test_legacy_order_and_removals(tmp_path):
    history = tmp_path / "合成"
    history.mkdir()
    implicit = {"profile": {}, "achievement": {}, "songs": []}
    delta = {
        "_meta": {
            "full": False,
            "source": "web-account",
            "synced_at": "2025-01-01",
            "ts": "2026-12-11T10:30:00+00:00",
        },
        "songs": [{"song_no": 7, "level": 1, "high_score": 12}],
        "songs_removed": [[7, 1], ["007", 2]],
    }
    fallback = history / "data_old.json"
    fallback.write_bytes(encode(implicit))
    os.utime(fallback, (1, 1))
    names = ["data_20261212_000000_000000_z.json", "data_20261212_000000_000000_a.json"]
    for name in names:
        (history / name).write_bytes(encode(delta))
    (tmp_path / "合成data.json").write_bytes(encode(implicit))
    rows = score_rows(Snapshot(tmp_path, "合成"))
    assert rows["source"] == [("合成", "legacy", True)]
    assert not rows["head"] and not rows["commit_record"]
    assert [row[3] for row in rows["observation"]] == [
        "current",
        "history/data_old.json",
        *["history/" + name for name in reversed(names)],
    ]
    _, old, *changes = rows["observation"]
    assert old[7:] == ("implicit_full", None, None, "mtime", None)
    assert changes[0][7:] == ("delta", "web-account", None, "filename", "2026-12-11T18:30:00.000000")
    assert [row[2:4] for row in rows["chart_score"]] == [(0, "upsert"), (1, "remove"), (2, "remove")]
    assert restore(rows, changes[0][4]) == delta
    assert restore(rows, old[4]) == implicit


def test_pruned_ancestor_does_not_create_commit(tmp_path):
    store = PublicationStore(tmp_path, "qa")
    with store.exclusive():
        first = store.adopt()
        last = store.commit({"current": b'{"songs":[]}'})
        store.commit({"current": b'{"songs":[]}'})
        store.collect()
    rows = score_rows(Snapshot(tmp_path, "qa"))
    assert rows["commit_record"][0][3:5] == (first["commitId"], "missing")
    assert ("qa", "missing_parent", last["commitId"], first["commitId"]) in rows["source_gap"]
    assert not rows["tombstone"]


@pytest.mark.parametrize(
    "doc",
    [
        {"profile": {}, "songs_removed": []},
        {
            "songs": [None, {}, {"song_no": 4, "level": "4", "ng_cnt": 3.5}],
            "songs_removed": [["legacy", "2"], [None], [], None, [1, 2]],
        },
        {
            "songs": [{"song_no": 9, "level": 5, "high_score": "7", "best_score_rank": 2**63}],
            "songs_removed": [[False, 2]],
        },
        {"songs": [], "_meta": {"mergeTopology": ["qa", 5, 5, None]}},
    ],
)
def test_irregular_history_is_preserved_and_flagged(tmp_path, doc):
    path = tmp_path / "qa"
    path.mkdir()
    (path / "data_history.json").write_bytes(encode(doc))
    rows = score_rows(Snapshot(tmp_path, "qa"))
    assert rows["source"] == [("qa", "history_only", False)]
    assert any(row[1] != "absent_current" for row in rows["source_gap"])
    assert encode(restore(rows, rows["observation"][0][4])) == encode(doc)


def test_no_current_or_later_event_can_supply_an_earlier_baseline(tmp_path):
    history = tmp_path / "qa"
    history.mkdir()
    full = encode({"_meta": {"full": True}, "songs": []})
    delta = encode({"_meta": {"full": False}, "songs": []})
    (tmp_path / "qadata.json").write_bytes(full)
    for i, item in enumerate([delta, full, delta]):
        (history / f"data_20261212_00000{i}_000000.json").write_bytes(item)
    rows = score_rows(Snapshot(tmp_path, "qa"))
    assert [r[2] for r in rows["source_gap"] if r[1] == "before_baseline"] == ["legacy/1"]
    assert [r[7] for r in rows["observation"]] == ["full", "delta", "full", "delta"]


@pytest.mark.parametrize("raw", [b"{", b'{"songs":[],"songs":[1]}', b'{"songs":[],"value":NaN}'])
def test_invalid_input_is_exportable_without_projecting_facts(tmp_path, raw):
    (tmp_path / "qadata.json").write_bytes(raw)
    rows = score_rows(Snapshot(tmp_path, "qa"))
    digest = sha256(raw).hexdigest()
    assert ("qa", "invalid_document", digest, None) in rows["source_gap"]
    assert rows["raw_record"] == [("qa", digest, len(raw), raw)]
    assert not rows["field_value"] and not rows["chart_score"]


def test_restore_enforces_digest_scope(tmp_path):
    (tmp_path / "qadata.json").write_bytes(encode({"songs": [{"song_no": 1, "level": 4}]}))
    rows = score_rows(Snapshot(tmp_path, "qa"))
    wrong_scope = ("other", *rows["chart_score"][0][1:])
    with pytest.raises(ValueError, match="different document"):
        restore_document([wrong_scope], rows["field_value"])
