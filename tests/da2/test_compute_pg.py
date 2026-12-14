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
