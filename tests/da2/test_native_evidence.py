"""Goal evidence uses only synthetic pulls and a disposable PostgreSQL database."""
import os
from hashlib import sha256

import pytest

from test_runtime_score import ID, canonical, isolated  # noqa: F401

pytestmark = pytest.mark.skipif(not os.getenv("DA2_TEST_SOCKET"), reason="requires a private DA2 cluster")


def test_content_hash_keeps_native_unicode_slashes_and_float_types():
    from taiko_store.score_content import score_content_hash

    row = {"profile": {"name": "テスト / 测试", "rating": 1.0}, "songs": []}
    original = r'{"_meta":{},"profile":{"name":"テスト \/ 测试","rating":1.0},"songs":[]}'
    expected = sha256(original.encode("utf-8")).hexdigest()
    assert score_content_hash(row) == expected
    row["_meta"] = {"content_sha256": expected}
    assert score_content_hash(row) == expected
    row["profile"]["rating"] = 1
    assert score_content_hash(row) != expected


def document():
    return {
        "profile": {"userid": ID, "name": "合成/テスト"},
        "achievement": {},
        "songs": [
            {"song_no": "10", "level": 4, "high_score": 480000, "option_flg": [0, "01"]},
            {"song_no": 10, "level": 3, "high_score": 450000, "extra": 1.0},
        ],
    }


def pull(data, source="wahlap"):
    from taiko_bot.runtime.player.center.userdata_storage import save_userdata

    save_userdata(ID, data, source=source)


def observe(root):
    from taiko_store import PublicationStore

    store = PublicationStore(root, ID)
    with store.shared():
        view = store.reader()
        return view.manifest, view.current_raw(), view.document(), store.repository.native_score_evidence(view.manifest)


@pytest.mark.parametrize("source", ["wahlap", "hiroba"])
def test_reordered_sparse_projection_is_bound_to_the_exact_receipt(isolated, source):
    pull(document(), source)
    view, raw, live, proof = observe(isolated)
    assert [s["level"] for s in live["songs"]] == [3, 4]
    assert "good_cnt" in live["songs"][0] and live["songs"][0]["good_cnt"] is None
    assert proof["contentSha256"] == live["_meta"]["content_sha256"]
    assert proof["revision"] == sha256(raw).hexdigest()
    pull(document(), source)
    assert observe(isolated)[0]["commitId"] == view["commitId"]
    data = document()
    data["songs"][0]["high_score"] += 1
    pull(data, source)
    next_proof = observe(isolated)[3]["contentSha256"]
    assert next_proof and next_proof != proof["contentSha256"]
    from taiko_store import PublicationStore

    store = PublicationStore(isolated, ID)
    with store.shared():
        assert store.repository.native_score_evidence(view)["contentSha256"] is None


def test_new_native_pull_recovers_a_stale_checksum_once(isolated):
    from taiko_store import PublicationStore

    pull(document())
    _, _, live, _ = observe(isolated)
    live["songs"][0]["high_score"] += 1
    store = PublicationStore(isolated, ID)
    with store.exclusive():
        store.commit({"current": canonical(live)})
    changed, _, _, rejected = observe(isolated)
    assert rejected["contentSha256"] is None
    upstream = {name: value for name, value in live.items() if name != "_meta"}
    pull(upstream)
    repaired, _, current, proof = observe(isolated)
    assert repaired["commitId"] != changed["commitId"]
    assert proof["contentSha256"] == current["_meta"]["content_sha256"]
    pull(upstream)
    assert observe(isolated)[0]["commitId"] == repaired["commitId"]


def test_current_column_edit_cannot_be_certified_by_an_older_observation(isolated):
    from da2.db import laboratory

    pull(document())
    assert observe(isolated)[3]["contentSha256"]
    with laboratory() as conn, conn, conn.cursor() as cur:
        cur.execute("UPDATE da2_slim.chart_score SET high_score=700000 WHERE source_id=%s", (ID,))
    assert observe(isolated)[3]["contentSha256"] is None


@pytest.mark.parametrize("change", ["duplicate", "unknown", "owner", "metric", "imported", "merged"])
def test_incomplete_or_untrusted_observation_never_certifies_a_goal(isolated, change):
    data = document()
    if change == "duplicate":
        data["songs"].append(dict(data["songs"][0]))
    elif change == "unknown":
        data["songs"][0]["song_no"] = 999999
    elif change == "metric":
        data["songs"][0]["high_score"] = "500000"
    elif change == "owner":
        data["profile"]["userid"] = "10000009"
    elif change == "merged":
        data["_meta"] = {"merge_topology": ["10000003"]}
    else:
        data["_meta"] = {"imported_via": "fixture"}
    pull(data)
    assert observe(isolated)[3]["contentSha256"] is None
