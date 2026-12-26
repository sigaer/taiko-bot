"""Restore the pre-delivery observation through real SLIM and RLS paths."""
import json
import os

import pytest

from test_growth_postgres import db, world  # noqa: F401
from test_makina_r2c_audit import ONE, QQ, bind, settle, sql
from test_makina_r2c_recovery import advance, interrupt, start


pytestmark = [pytest.mark.usefixtures("score_contracts", "empty_score_database"),
              pytest.mark.skipif(not os.getenv("DA2_TEST_SOCKET"), reason="requires private DA2 test cluster")]


@pytest.mark.parametrize("other,early", [(False, True), (True, True), (True, False)])
def test_recovered_goal_is_scoped_to_its_actual_delivery(world, monkeypatch, other, early):
    from experience import iso
    from test_r2b_goals import score
    from taiko_bot.makina import goal_rewards, progress_index
    from taiko_bot.makina.release_calendar import WEEK

    w = start(world, "wahlap")
    if other:
        bind(w, QQ)
        assert settle(w, QQ)["settled"] == 0
    w.now += 240
    w.fx.offer([score(1)])
    w.deliver()
    settle(w, ONE)
    at = w.now + (-60 if early else 60)
    row = w.rows[0]
    row.update(stage_cnt=9, high_score=915000, best_score_rank=5, update_datetime=iso(at))
    missing = advance(w)
    if other:
        assert settle(w, QQ)["settled"] == 1
        if early:
            row["update_datetime"] = iso(w.now + WEEK - 15)
        advance(w, seconds=WEEK)
    else:
        advance(w, 1, 915000)
    with monkeypatch.context() as patch:
        interrupt(patch, missing)
        settle(w)
        assert sql(w, "SELECT count(*) FROM practice_evidence_gap")[0][0] > 0
        if not other:
            advance(w, 1, 960000, seconds=WEEK)
            settle(w)
        paid = sql(w, "SELECT id,kind,exp,sand,bond FROM reward")
    advance(w)
    settle(w)
    if other:
        settle(w, QQ)
    settle(w)
    assert sql(w, "SELECT count(*) FROM practice_evidence_gap") == [(0,)]
    assert set(paid) <= set(sql(w, "SELECT id,kind,exp,sand,bond FROM reward"))
    if other:
        assert sql(w, "SELECT count(slot),sum(growth) FROM weekly_reward_opportunity") == [(1, 8)]
        assert sql(w, "SELECT count(*) FROM practice_event WHERE kind='play'") == [(1,)]
        assert sql(w, "SELECT exp,sand FROM reward WHERE kind='GoalReward'") == ([] if early else [(6, 6)])
    else:
        assert sql(w, "SELECT count(*) FROM practice_event WHERE kind='play'") == [(3,)]
        assert sql(w, "SELECT count(*) FROM practice_event WHERE kind='correction'")[0][0] >= 2
    if early:
        assert not any('goal' in json.loads(d).get('tags', ()) for d, in sql(w, "SELECT detail FROM personal_memory"))
    with w.engine.ledger.snapshot() as conn:
        facts = list(goal_rewards.facts(conn, w.fx.player))
        assert [f['kind'] for f in facts] == ([] if early else ['goal'])
        assert progress_index.audit(conn, w.fx.player, w.engine.rules, deep=True)
