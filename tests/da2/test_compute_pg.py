"""PostgreSQL-only cold start of catalog and calculation inputs."""

from hashlib import sha256
import gzip
import json
import os
from uuid import uuid4

import pytest

pytestmark = pytest.mark.skipif(not os.getenv("DA2_TEST_SOCKET"), reason="dedicated cluster required")


def test_offline_worker_materials(monkeypatch, tmp_path):
    from da2.db import laboratory
    from da2 import catalog, control, compute
    from taiko_bot.services.sync_dispatch_targets import get_sync_targets
    from taiko_bot.portfolio import inputs, policy
    from taiko_bot.portfolio.public_materials import PublicMaterials
    from taiko_bot.portfolio.precompute import PrecomputeQueue
    from taiko_bot.portfolio.catalog_structure import SCHEMA, OFFICIAL
    from taiko_bot.portfolio.calculation_worker import public_revision
    from taiko_bot.portfolio.catalog_material import load_material
    from taiko_bot.catalog_identity import load_identity_map
    from taiko_bot.portfolio.acceptance import digest

    monkeypatch.delenv("TAIKO_DA2_RUN_ID", raising=False)
    run = str(uuid4())
    hidden = tmp_path / "not-mounted"
    songs = hidden / "songs"
    files = dict(
        zip(
            catalog.FILES,
            (b'[{"id":2,"legacy_ids":[1]}]', b"[]", b'{"songs":{}}', b"[]", b"id,title\n2,test\n"),
            strict=True,
        )
    )
    files.update({n: b"[]" for n in catalog.OPTIONAL})
    targets = get_sync_targets()
    header = dict(schema=SCHEMA, official=dict(source=OFFICIAL, complete=True), count=1, algorithm="v1")
    chart = dict(id="song:2:course:4", title="test")
    line = json.dumps(chart).encode() + b"\n"
    footer = dict(dataHash=sha256(line).hexdigest())
    index = gzip.compress(json.dumps(header).encode() + b"\n" + line + json.dumps(footer).encode())
    config = dict(structureIndex=str(hidden / "seed.gz"))
    accepted = b'{"rows":[]}'
    player = "player:offline"
    descriptor = dict(
        playerId=player,
        acceptedPortfolio=str(hidden / "receipt"),
        acceptedPortfolioSHA256=sha256(accepted).hexdigest(),
    )
    materials = {
        hidden / "inputs/catalog.json": ("document", json.dumps(config).encode()),
        hidden / "inputs" / ("player-" + digest(player) + ".json"): (
            "document",
            json.dumps(descriptor).encode(),
        ),
        hidden / "receipt": ("document", accepted),
        hidden / "seed.gz": ("index", index),
        hidden / "timeline.gz": ("sequence", gzip.compress(line)),
    }
    with laboratory() as c:
        control.seed(c, run, "qa", "r3-v1", 7, 32, targets)
        expected = catalog.seed(c, run, files)
        compute.seed(c, run, materials)
        compute.seed(c, run, materials)
        with pytest.raises(ValueError):
            control.seed(c, run, "qa", "0.40.1", 7, 32, targets)
        with pytest.raises(ValueError):
            compute.seed(c, run, {hidden / "receipt": ("document", b"{}")})
        with pytest.raises(ValueError):
            catalog.seed(c, run, {**files, "song_alias.json": b'[{"id":2}]'})
    monkeypatch.setenv("TAIKO_DA2_RUN_ID", run)
    monkeypatch.setenv("TAIKO_RECOMMENDATION_POLICY", "unknown")
    assert get_sync_targets() == targets and policy.selected() == policy.R3
    queue = PrecomputeQueue(None)
    assert (queue.delay, queue.limit) == (7, 32)
    assert inputs.revision(songs) == expected
    assert load_identity_map(songs / "song_data.json") == {1: 2}
    assert inputs.read_constants(songs / "constants_id_v2.csv").splitlines() == ["id,title", "2,test"]
    assert inputs.accepted_portfolio(inputs.player_inputs(hidden, player)) == {"rows": []}
    assert list(compute.sequences(hidden / "timeline.gz")) == [chart]
    with PublicMaterials().activate():
        assert load_material(hidden, songs, inputs.read(hidden / "inputs/catalog.json")) == (
            header,
            {chart["id"]: chart},
            {},
        )
        assert public_revision(hidden, songs) == public_revision(hidden, songs)
    assert not hidden.exists()
    with pytest.raises(FileNotFoundError):
        inputs.read(hidden / "omitted.json")
    monkeypatch.setenv("TAIKO_DA2_RUN_ID", str(uuid4()))
    with pytest.raises(ValueError):
        policy.selected()


def test_running_bot_reloads_derived_lookups_after_catalog_publish(monkeypatch):
    """A daily publish can change songs and relations without changing titles."""
    from da2 import catalog
    from da2.db import laboratory
    from taiko_bot.runtime.player.center import arcade_map, dojo_score, draw_dress, song_title_showcase
    from taiko_bot.runtime.player.center.progress_support import dani_progress, dojo_score as progress_dojo
    from taiko_bot.services.title_catalog import title_catalog_cache

    monkeypatch.delenv("TAIKO_DA2_RUN_ID", raising=False)
    monkeypatch.delenv("TAIKO_TITLE_REFRESH_SOCKET", raising=False)
    run = str(uuid4())
    levels = dict.fromkeys(("level_1", "level_2", "level_3", "level_4", "level_5"), 6)
    stable = dict(levels, id=200, song_name="常驻", shelf_status=0)
    songs = json.dumps([dict(stable, id=100), stable]).encode()
    rating = b'{"songs":{"100":{"id":100,"level":4}},"const_table":{"const_to_score":{"1.0":0.1}}}'
    files = dict(zip(catalog.FILES, (songs, songs, rating, b"[]", b"id,title,level\n"), strict=True))
    titles = {"titles": [dict(uid=1, name="称号", rarity=2, subtitle="？？？", sort_no=1, unlock=True)]}

    @title_catalog_cache
    def related_song():
        return draw_dress._load_song_title_map()[100]

    with laboratory() as conn:
        catalog.seed(conn, run, files)
        monkeypatch.setenv("TAIKO_DA2_RUN_ID", run)
        for shelf, name in enumerate(("首版", "新版")):
            song = dict(levels, id=100, song_name=name, level_4=6 + shelf, shelf_status=shelf)
            grade = {"grades": [{"grade": name}]}
            published = {
                "song_data.json": [song, stable],
                "grade_dojo_nijiiro_2025_simple.json": grade,
                "city.json": [dict(city_code="x", name=name, province_code="1")],
                "title_catalog_cache.json": titles,
            }
            with conn, conn.cursor() as cur:
                cur.execute("UPDATE catalog.release SET revision=%s WHERE run_id=%s", (name, run))
                for dataset, payload in published.items():
                    raw = json.dumps(payload).encode()
                    cur.execute(
                        """INSERT INTO catalog.dataset(run_id,name,digest,byte_size,row_count,original_bytes)
                           VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT(run_id,name) DO UPDATE
                           SET digest=excluded.digest,byte_size=excluded.byte_size,original_bytes=excluded.original_bytes""",
                        (run, dataset, sha256(raw).hexdigest(), len(raw), 2 if dataset == "song_data.json" else 1, raw),
                    )
                    cur.execute(
                        """INSERT INTO catalog.item(run_id,name,ordinal,attributes) VALUES(%s,%s,0,%s)
                           ON CONFLICT(run_id,name,ordinal) DO UPDATE SET attributes=excluded.attributes""",
                        (run, dataset, json.dumps(song if dataset == "song_data.json" else payload)),
                    )
            assert related_song() == name
            assert song_title_showcase._load_song_lookup()[3][100, 4] == 6 + shelf
            assert arcade_map._load_city_entries()[0].name == name
            assert dojo_score.load_grade_name_map() == progress_dojo.load_grade_name_map() == {1: name}
            assert dani_progress._load_grade_payload("2025")["grades"] == grade["grades"]
            plays = [{"song_no": 100, "level": 4}] * 1500
            before = draw_dress._load_song_display_map.cache_info()
            assert draw_dress._resolve_my_don_panel_level({}, plays) == 4 + shelf
            after = draw_dress._load_song_display_map.cache_info()
            assert (after.hits + after.misses) - (before.hits + before.misses) == 1
