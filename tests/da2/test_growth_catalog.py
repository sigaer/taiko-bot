"""Growth must register the exact bytes of a SLIM seed without legacy song blobs."""
import os
from uuid import uuid4

import pytest


@pytest.mark.skipif(not os.getenv("DA2_TEST_SOCKET"), reason="requires a private DA2 cluster")
def test_growth_registration_rejects_foreign_seed_bytes(empty_score_database):
    from da2.catalog import seed
    from da2.db import laboratory
    from da2.models import register_growth

    run = str(uuid4())
    files = {
        "song_data.json": b'[{"id":1001,"song_name":"Demo","shelf_status":0,"level_3":7}]',
        "song_data_raw.json": b"[]",
        "taiko_goku_onis.json": b"[]",
        "constants_id_v2.csv": b"id,level",
        "rating_structured_with_ids.json": b'{"songs":{}}',
        "song_alias.json": b'[{"id":1001,"aliases":["fixture"]}]',
    }
    with laboratory() as conn:
        seed(conn, run, files)
        for name in ("song_data.json", "rating_structured_with_ids.json", "song_alias.json"):
            with pytest.raises(ValueError, match="do not match the seeded catalog"):
                register_growth(conn, run, {**files, name: files[name] + b" "})
        revision = register_growth(conn, run, files)
        assert revision and register_growth(conn, run, files) == revision
