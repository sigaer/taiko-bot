"""No v5 Makina writers. Replay only the real inputs preserved across a guarded outage."""
import asyncio
import json

import pytest

from r2c_upgrade_journey import (
    DAY, START, WEEK, action, conflicting_heads, duplicate_probe, economy, execute, play, query, reset_probe,
)


def blocked(w, verb):
    with pytest.raises(RuntimeError, match="settlement paused"):
        execute(w, verb)


def maintenance(w, state, backend):
    from taiko_bot.makina import service

    assert w.engine.settlement_paused
    for text in ("makina", "真希奈 商品 28", "makina 兑换 28", "makina 结算", "makina 确认分享"):
        assert asyncio.run(w.command(text)) == service.NOTICE
    assert "维护" in service.NOTICE and "结算" in service.NOTICE
    for verb in ("settle", "equip", "quote", "purchase"):
        blocked(w, verb)
    assert economy(w) == state["economy"]
    state["paused"] = True
    state["frozen"] = {str(week): json.loads(raw) for week, raw in query(w, "SELECT week,rules FROM cycle")}
    duplicate_probe(w, state, backend, attempt=blocked)
    reset_probe(w, state, deleted=True, attempt=blocked)
    reset_probe(w, state, deleted=False, attempt=blocked)
    play(w, {3: 910000, 9: 865000})
    state["pass"] = w.now - 20
    play(w, {3: 950000, 9: 889000, 11: None})
    state["gold"] = w.now - 20
    w.now = START + WEEK + DAY
    play(w, {13: 860000, 15: 850000, 17: None})
    w.now = START + 2 * WEEK + DAY
    saved = query(w, "SELECT * FROM practice_delivery_sync ORDER BY delivery")
    w.fx.offer([action(i) for i in (10, 12, 14)])
    w.deliver()  # Full v5 signed receipt. Its cursor stays at the pre-rollback value.
    args = w.fx.reader, w.fx.actor, w.fx.player, w.engine, w.now
    assert service.sync_sheet_delivery(*args) is False
    assert service.settle_for_sheet(*args) == frozenset()
    assert query(w, "SELECT * FROM practice_delivery_sync ORDER BY delivery") == saved
    state["receipts"] = len(saved)
    play(w, {10: None, 12: None, 14: None})
    w.now = START + 3 * WEEK + DAY
    conflicting_heads(w)
    assert economy(w) == state["economy"]
    print("Guarded program retained scores, recommendation receipt and unchanged assets", backend, flush=True)


def recovered(w, state):
    # Both target events must exist with their own clocks. The week's best
    # payout in a single recovery is the full gold, not pass plus full gold.
    key = state["new_target"][0]
    rows = query(w, "SELECT kind,occurred_at FROM practice_event WHERE target_id=? ORDER BY id", key)
    print("Replay chart 3", query(w, "SELECT kind,occurred_at,reward_week FROM practice_event "
                                   "WHERE chart='song:3:course:4' ORDER BY id"), flush=True)
    assert rows == [("goal", state["pass"]), ("gold", state["gold"])], rows
    plays = query(w, "SELECT occurred_at FROM practice_event WHERE chart='song:3:course:4' AND kind='play' ORDER BY id")
    assert plays == [(state["pass"],), (state["gold"],)], plays
    paid = query(w, "SELECT reference,exp,sand FROM reward WHERE kind='GoalReward' AND week=?", START)
    assert [(json.loads(r)["grade"], e, s) for r, e, s in paid] == [("gold", 10, 10)], paid
    assert query(w, "SELECT COUNT(*) FROM practice_delivery_sync") == [(state["receipts"] + 1,)]
    current = {str(k): json.loads(raw) for k, raw in query(w, "SELECT week,rules FROM cycle")}
    assert all(current[week] == rules for week, rules in state["frozen"].items())
    for index, charts in ((1, (13, 15, 17)), (2, (10, 12, 14))):
        week = START + index * WEEK
        expected = sorted((f"song:{i}:course:4",) for i in charts)
        assert query(w, "SELECT chart FROM weekly_reward_opportunity WHERE week=? AND slot IS NOT NULL ORDER BY chart",
                     week) == expected
        assert query(w, "SELECT chart FROM practice_event WHERE kind='play' AND reward_week=? ORDER BY chart",
                     week) == expected
        assert current[str(week)]["weekly_bond"]["version"] == "makina.weekly-bond/1.0.0"
        assert query(w, "SELECT SUM(bond) FROM reward WHERE week=?", week) == [(2,)]
    print("Recovered two grade events, one gold payment, two closed weeks and one signed receipt", flush=True)
