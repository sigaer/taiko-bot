"""Compare every field with the all-receipt query in the same private snapshot."""
import os
from statistics import median
from time import perf_counter
from unittest.mock import patch

import pytest

from test_growth_postgres import db, world, execute  # noqa: F401

pytestmark = [pytest.mark.usefixtures("score_contracts", "empty_score_database"), pytest.mark.skipif(
    not os.getenv("DA2_TEST_SOCKET"), reason="requires private DA2 cluster")]


def _all_receipts(tx, player, groups):
    from taiko_bot.makina import shared_experience_query as history
    sought = "WITH sought(chart,pub) AS (VALUES " + ",".join("(?,?)" for _ in groups) + ") "
    pick = ("SELECT p.id FROM sought s CROSS JOIN practice_event p "
            "WHERE p.player=? AND p.chart=s.chart AND p.publication=s.pub")
    args = [i for chart, pub in groups for i in (chart, pub)]
    return tx.execute(history._FACTS + history._ids(tx, sought + pick), (player, *args, player)).fetchall()


def _compare(tx, grant, now, count, requested, expected, *, unseen=True):
    from taiko_bot.makina import shared_experience_query as history

    def reference(*args, **opts):
        with patch.object(history, "_published", _all_receipts):
            return history.latest(*args, **opts)

    methods = reference, history.latest
    ms = [[], []]
    runs = 10 if os.environ.get("R2C_TIME_LATEST") else 1
    for i in range(runs):
        results = []
        for sel in (i % 2, 1 - i % 2):
            begin = perf_counter()
            result = methods[sel](tx, grant, now, requested, None, unseen=unseen, archive=True)
            ms[sel].append(1000 * (perf_counter() - begin))
            results.append({head: {f.id: f for f in batch} for head, batch in result.items()})
        assert results[0] and results[0] == results[1]
        facts = [fact for batch in results[0].values() for fact in batch.values()]
        assert any(f.spec.get("origin") == "self" and not f.target_id for f in facts)
        signed = {f.kind for f in facts if f.target_id}
        if expected:
            assert expected in signed
        else:
            assert not signed
    if runs > 1:
        print("latest", count, requested, expected, unseen, [round(median(r[1:]), 2) for r in ms])


def test_pages_include_siblings_and_original_goal_on_promotion(world):  # noqa: F811
    from experience import iso
    from taiko_bot.makina.release_calendar import ANCHOR
    w = world(catalog_size=380)
    w.now = ANCHOR + 250
    w.rows.extend(dict(w.rows[0], song_no=i, update_datetime=iso(w.now - 200))
                  for i in range(len(w.rows) + 1, 381))
    w.publish(w.now - 5)
    execute(w)
    # Two small mixed publications must fit on the first page. The target
    # has its own play + PB siblings in addition to the ordinary/gold facts.
    for count, score, expected in ((2, 0, None), (10, 0, None), (100, 0, None),
                                   (2, 915000, "goal"), (2, 955000, "gold")):
        w.now += 600
        for row in w.rows[-count:] + ([w.rows[1]] if score else []):
            value = score if row["song_no"] == 2 else row["high_score"] + 1000
            row.update(stage_cnt=row["stage_cnt"] + 1, high_score=value, update_datetime=iso(w.now - 15))
        w.publish(w.now - 3)
        execute(w)
        with w.fx.reader.grant(w.fx.actor) as grant, w.engine.ledger.snapshot() as tx:
            for requested in (4, 20, 40) if count == 100 else (4,):
                _compare(tx, grant, w.now, count, requested, expected)
            if score:
                _compare(tx, grant, w.now, count, 40, expected, unseen=False)
