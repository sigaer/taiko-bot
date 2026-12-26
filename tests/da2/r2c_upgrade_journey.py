"""One synthetic player over four independent interpreter and business sessions."""
import asyncio
import json
import os
import sqlite3

from experience import World, iso
from test_native import NativeFixture, action
from taiko_bot.makina.engine import GrowthEngine
from taiko_bot.makina.reward_weeks import WEEK, week_start
from taiko_store import PublicationStore

DAY = 86400
START = int(os.environ["R2C_START"])


def forbid(*args, **kwargs):
    raise AssertionError("unexpected legacy storage")


def resume(root, path, phase, backend):
    if backend == "postgres":
        import test_native
        sqlite3.connect = test_native._Connection = forbid
        if phase == "baseline":
            from taiko_bot.runtime.player.center.bot_binding_mutation import mutate_bot_binding
            mutate_bot_binding("onebot_v11:100000", "upsert", value="10001", source="wahlap",
                               connection_factory=forbid)
    if phase == "baseline":
        root.mkdir()
        w = World(root, delivered=False)
        w.now = START - WEEK + DAY
        state = {}
    else:
        state = json.loads(path.read_text())
        # Only the catalog fixture directory is disposable. The ledger,
        # Publication, batch store and practice receipts survive the restart.
        (root / "songs").rename(root / ("catalog-" + phase))
        w = World.__new__(World)
        w.fx = NativeFixture(root)
        w.path = root / "makina/growth.sqlite3"
        w.engine, w.rows, w.now = GrowthEngine(w.path), state["rows"], state["time"] + 120
        with PublicationStore(w.fx.userdata, w.fx.player).shared() as source:
            w.fx.publication = source.reader().manifest
            w.fx.current = source.reader().decoded()
            assert w.fx.publication["commitId"] == state["head"]
    return w, state


def execute(w, verb="view", number=None):
    with w.fx.reader.grant(w.fx.actor) as grant:
        return w.engine.execute(grant, verb, number, now=w.now, validate=grant.verify)


def query(w, statement, *args):
    with w.engine.ledger.snapshot() as tx:
        return [tuple(row) for row in tx.execute(statement, args)]


def say(w, *pages):
    for page in pages:
        w.now += 2
        result = asyncio.run(w.command("makina " + page))
        assert result and not any(token in result for token in ("暂不可用", "稍后重试", "出了点", "没有这个命令")), (
            page, result[:100])


def play(w, scores):
    w.now += 120
    for index, pb in scores.items():
        row = w.rows[index - 1]
        row.update(stage_cnt=row["stage_cnt"] + 1, clear_cnt=row["clear_cnt"] + 1,
                   high_score=pb or row["high_score"], update_datetime=iso(w.now - 20))
    w.publish(w.now - 5)


def old_account(w):
    from taiko_bot.makina.economy import load_rules
    from taiko_bot.makina.ledger import credit
    from taiko_bot.makina.weekly_budget import ensure_week

    w.deliver()
    assert execute(w)["settled"] == 0
    rules = load_rules()
    # Seed an earlier player's savings via the old release's real entitlement
    # and profile writes. Each synthetic past week stays below all caps.
    with w.fx.reader.grant(w.fx.actor) as grant, w.engine.ledger.transaction() as tx:
        for i in range(18, 0, -1):
            week = week_start(w.now) - i * WEEK
            ensure_week(tx, grant, week, w.now, rules, w.engine.policy)
            credit(tx, w.fx.player, dict(week=week), rules, "Fixture", "opening", week + DAY, "", "",
                   exp=90, sand=75, bond=2)
    play(w, {2: 945000})
    assert execute(w, "settle")["settled"] > 0
    assert execute(w, "quote", 23)["collection_outcome"] == "confirm"
    assert execute(w, "purchase", 23)["collection_outcome"] == "purchased"
    assert execute(w, "equip", 23)["collection_outcome"] == "equipped"
    say(w, "成就", "背包", "共同经历")
    assert query(w, "SELECT count(*) FROM purchase") == [(1,)]


def candidate(w, state):
    from taiko_bot.makina.release_calendar import ANCHOR

    assert START == ANCHOR
    w.now = START + DAY
    say(w, "", "羁绊", "商店")
    assert not query(w, "SELECT chart FROM weekly_reward_opportunity WHERE week=?", START)
    card = action(3)
    expiry = w.now + WEEK
    card["evidence"] = dict(b4={"actionability": {"readiness": "ready_now"}},
                            details={"b4ValidUntil": iso(expiry)})
    w.fx.offer([card])
    w.deliver()
    execute(w)
    choices = [(key, json.loads(spec)) for key, spec in query(w, "SELECT id,spec FROM practice_target")]
    matches = [(k, s) for k, s in choices if s["chart"] == "song:3:course:4"]
    assert {s["category"] for _, s in matches} == {"score_growth", "replay"}
    assert all(s["predictionUntil"] == expiry and "predictionUntil" not in s["action"] for _, s in matches)
    [(key, spec)] = [(k, s) for k, s in matches if s["category"] == "score_growth"]
    state["new_target"] = [key, spec]
    say(w, f"加入清单 目标 {key}", "清单")
    assert query(w, "SELECT target_id FROM practice_checklist") == [(key,)]
    play(w, {5: 875000, 7: None})
    say(w, "结算", "个人回忆", "收藏回忆 1", "衣橱")
    assert query(w, "SELECT count(*) FROM personal_memory WHERE favorite_at IS NOT NULL") == [(1,)]
    assert query(w, "SELECT chart FROM weekly_reward_opportunity WHERE week=? AND slot IS NOT NULL ORDER BY chart",
                 START) == [("song:5:course:4",), ("song:7:course:4",)]
    assert query(w, "SELECT count(*) FROM practice_event WHERE kind='play' AND target_id IS NULL AND reward_week=?",
                 START) == [(2,)]
    for number, expected in ((303, "worn"), (305, "equipped")):
        assert execute(w, "quote", number)["collection_outcome"] == "confirm"
        assert execute(w, "purchase", number)["collection_outcome"] == "purchased"
        assert execute(w, "equip", number)["collection_outcome"] == expected
    state["memory"] = query(w, "SELECT memory_key,favorite_at FROM personal_memory WHERE favorite_at IS NOT NULL")
    state["wear"] = query(w, "SELECT item_id FROM equipped_item ORDER BY item_id")
    state["title"] = query(w, "SELECT item_id FROM equipped_title")
    assert state["wear"] and state["title"]


def duplicate_probe(w, state, backend, *, attempt=execute):
    # One high duplicate would grant both a weekly slot and the goal on v5 PG.
    w.now += 120
    w.rows.append(dict(w.rows[2], high_score=982000, stage_cnt=9, update_datetime=iso(w.now - 5)))
    w.publish(w.now - 2)
    attempt(w, "settle")
    chart = "song:3:course:4"
    awarded = query(w, "SELECT kind FROM practice_event WHERE chart=?", chart)
    before, after = state["economy"], economy(w)
    print("Duplicate #3 while on", os.environ["R2C_PROBE"], "events", awarded,
          "balances", before["assets"], after["assets"], flush=True)
    assert not awarded and before == after, "ambiguous official goal earned credit"
    assert not query(w, "SELECT week FROM weekly_reward_opportunity WHERE chart=?", chart)
    w.rows.pop()
    w.now += 120
    w.publish(w.now - 5)
    attempt(w, "settle")
    assert economy(w) == before
    # A raw partial snapshot can contain a complete-looking, high-scoring row.
    # It must not raise a goal or poison the high-water mark on fallback.
    from taiko_bot.makina.native import NativeReadError

    w.now += 120
    row = dict(w.rows[2], stage_cnt=10, high_score=996000, update_datetime=iso(w.now - 20))
    partial = dict(songs=[row], _meta=dict(source=w.fx.source, source_account=w.fx.player,
                                           full=False, merge_topology=[], synced_at=iso(w.now - 5)))
    if backend == "postgres":
        from uuid import uuid4
        from da2.runtime import session
        from da2.slim import repository as slim
        from pytest import raises
        from taiko_store.publication import PublicationError

        first = w.fx.publication
        with raises(PublicationError, match="delta document cannot replace current state"):
            w.fx.publish(partial)
        with session("score") as cur:
            delta = slim.write_delta(cur, w.fx.player, request_key="rollback-qa", commit_id=uuid4().hex,
                                      sequence=first["sequence"] + 1, parent=first["commitId"],
                                      expected_base=first["lastSnapshotKey"], rows=[row])
            assert slim.state(cur, w.fx.player, include_history=False).manifest["partialCurrent"]
            assert delta["previousCommitId"] == first["commitId"]
        with raises(NativeReadError, match="unavailable"):
            attempt(w, "settle")
    else:
        w.fx.publish(partial)
        attempt(w, "settle")
    assert not query(w, "SELECT week FROM weekly_reward_opportunity WHERE chart=?", chart)
    assert economy(w) == before
    w.now += 120
    w.publish(w.now - 5)
    attempt(w, "settle")
    assert economy(w) == before
    print("Partial #3 produced no credits before the complete receipt")


def reset_probe(w, state, *, deleted, attempt=execute):
    chart = "song:3:course:4"
    before = state["economy"]
    baseline = w.rows[2].copy()

    def reobserve(label):
        w.now += 120
        w.publish(w.now - 5)
        attempt(w, "settle")
        awarded = query(w, "SELECT kind FROM practice_event WHERE chart=?", chart)
        after = economy(w)
        print("Deletion" if deleted else "Counter reset", label, "events", awarded, "assets", after["assets"])
        assert not awarded and before == after, "old account credited a reset or deleted score"
        assert not query(w, "SELECT week FROM weekly_reward_opportunity WHERE chart=?", chart)

    if deleted:
        w.rows.pop(2)
        reobserve("missing")
        w.rows.insert(2, baseline)
    w.rows[2] = dict(baseline, stage_cnt=1, clear_cnt=1, high_score=baseline["high_score"] + 10000,
                     update_datetime=iso(w.now + 100))
    reobserve("reappears with one play")
    w.rows[2] = baseline
    reobserve("restored old count")
    # This could be the first complete restoration of prior maxima. The
    # genuine subsequent 910000 and 950000 score increases must still work.
    w.rows[2] = dict(baseline, stage_cnt=baseline["stage_cnt"] + 1,
                     high_score=baseline["high_score"] + 20000, update_datetime=iso(w.now + 100))
    reobserve("above old floor")


def legacy_reader(w, state, backend):
    if backend == "postgres":
        from da2.db import SQL, install
        from r2c_upgrade_stage import admin
        import pytest

        with admin() as conn, pytest.raises(ValueError, match="unexpected schema history"):
            install(conn, "growth", SQL / "growth.sql")
    if os.environ.get("R2C_PROBE") == "guarded":
        from r2c_guarded_journey import maintenance
        return maintenance(w, state, backend)
    # Deliberately run the old binary's real command paths against new goods
    # and a frozen recommendation with the optional predictionUntil field.
    key, spec = state["new_target"]
    [(saved,)] = query(w, "SELECT spec FROM practice_target WHERE id=?", key)
    assert json.loads(saved) == spec
    say(w, "", "任务", "成就", "商店", "背包", "羁绊", "共同经历")
    old = execute(w)
    assert old["available_sand"] == state["economy"]["assets"][-1]
    assert execute(w, "quote", 23)["collection_outcome"] == "owned"
    assert execute(w, "quote", 303)["collection_outcome"] == "missing"
    assert execute(w, "purchase", 303)["collection_outcome"] == "missing"
    assert execute(w, "equip", 305)["collection_outcome"] == "unowned"
    assert economy(w) == state["economy"]
    probe = os.environ.get("R2C_PROBE")
    if probe == "duplicate":
        duplicate_probe(w, state, backend)
    if probe == "deletion":
        reset_probe(w, state, deleted=True)
    play(w, {3: 910000, 9: 865000})
    execute(w, "settle")
    assert query(w, "SELECT status FROM practice_target WHERE id=?", key) == [("completed",)]
    play(w, {3: 950000, 9: 889000, 11: None})
    execute(w, "settle")
    assert query(w, "SELECT kind FROM practice_event WHERE target_id=? AND kind IN ('goal','gold') ORDER BY id",
                 key) == [("goal",), ("gold",)]
    payments = query(w, "SELECT reference,exp,sand FROM reward WHERE kind='GoalReward' AND week=? ORDER BY id",
                     START)
    assert [json.loads(row[0])["grade"] for row in payments] == ["pass", "gold"], payments
    assert all(0 < exp == sand for _, exp, sand in payments)
    state["goal_payments"] = payments
    assert query(w, "SELECT count(*) FROM weekly_reward_opportunity WHERE week=? AND chart=?",
                 START, "song:3:course:4") == [(1,)]
    # Let the old code cross the week boundary before code restoration.
    w.now = START + WEEK + DAY
    execute(w, "settle")
    [(old_rules,)] = query(w, "SELECT rules FROM cycle WHERE week=?", START + WEEK)
    assert "weekly_bond" not in json.loads(old_rules)
    play(w, {13: 860000, 15: 850000, 17: None})
    execute(w, "settle")
    say(w, "结算", "历史")
    # The next week has real old-code play rewards, no free practice
    # to supplement and an old-code close before the rollback ends.
    w.now = START + 2 * WEEK + DAY
    w.fx.offer([action(i) for i in (10, 12, 14)])
    w.deliver()
    execute(w)
    play(w, {10: None, 12: None, 14: None})
    execute(w, "settle")
    w.now = START + 3 * WEEK + DAY
    execute(w, "settle")
    first, second = START + WEEK, START + 2 * WEEK
    assert not query(w, "SELECT chart FROM weekly_reward_opportunity WHERE week=?", first)
    assert query(w, "SELECT chart FROM weekly_reward_opportunity WHERE week=? ORDER BY chart", second) == [
        (f"song:{i}:course:4",) for i in (10, 12, 14)]
    behaviors = query(w, "SELECT behaviors FROM weekly_reward_opportunity WHERE week=?", second)
    old_bond = query(w, "SELECT sum(bond) FROM reward WHERE week=?", second)
    print("One direction on main", behaviors, old_bond)
    assert old_bond == [(0,)]
    state["frozen"] = {str(week): json.loads(raw) for week, raw in
                       query(w, "SELECT week,rules FROM cycle WHERE week<=?", second)}
    assert all("weekly_bond" not in state["frozen"][str(week)] for week in (first, second))
    state["rec_plays"] = query(w, "SELECT id FROM practice_event WHERE reward_week=? ORDER BY id", second)

    conflicting_heads(w)


def conflicting_heads(w):
    # Old SLIM stored both raw rows but silently chose one live chart. A
    # resumed reader must not credit that apparent PB or play-count delta.
    w.now += 120
    w.rows.append(dict(w.rows[19], high_score=910000, stage_cnt=1, clear_cnt=1, update_datetime=iso(w.now - 20)))
    w.publish(w.now - 5)
    w.rows.pop()
    w.now += 120
    w.rows[19].update(high_score=927000, stage_cnt=2, clear_cnt=2, update_datetime=iso(w.now - 20))
    w.rows.append(dict(w.rows[0], high_score=978001, stage_cnt=9, update_datetime=iso(w.now - 20)))
    w.publish(w.now - 5)


def restored(w, state):
    for key, statement in (
            ("memory", "SELECT memory_key,favorite_at FROM personal_memory WHERE favorite_at IS NOT NULL"),
            ("wear", "SELECT item_id FROM equipped_item ORDER BY item_id"),
            ("title", "SELECT item_id FROM equipped_title")):
        assert query(w, statement) == [tuple(row) for row in state[key]]
    say(w, "结算", "羁绊", "背包", "衣橱", "个人回忆", "回信", "清单")
    conflicts = query(w, "SELECT chart,kind FROM practice_event WHERE chart IN ('song:1:course:4','song:20:course:4')")
    assert not conflicts, conflicts
    print("Both old head and superseded raw chart conflicts excluded")
    key = state["new_target"][0]
    assert query(w, "SELECT status FROM practice_target WHERE id=?", key) == [("completed",)]
    charts = query(w, "SELECT chart FROM weekly_reward_opportunity WHERE week=? AND slot IS NOT NULL ORDER BY chart", START)
    assert {item[0] for item in charts} == {f"song:{i}:course:4" for i in (3, 5, 7, 9, 11)}, charts
    assert len(charts) == 5
    assert query(w, "SELECT count(*) FROM practice_event WHERE kind='play' AND chart='song:9:course:4'") == [(2,)]
    assert query(w, "SELECT count(*) FROM practice_event WHERE kind='play' AND chart='song:11:course:4'") == [(1,)]
    [(bond,)] = query(w, "SELECT sum(bond) FROM reward WHERE week=?", START)
    assert 2 <= bond <= 4
    if state.get("paused"):
        from r2c_guarded_journey import recovered
        recovered(w, state)
    else:
        assert query(w, "SELECT reference,exp,sand FROM reward WHERE kind='GoalReward' AND week=? ORDER BY id",
                     START) == [tuple(row) for row in state["goal_payments"]]
    restored_week = query(w, "SELECT chart FROM weekly_reward_opportunity WHERE week=? AND slot IS NOT NULL",
                          START + WEEK)
    assert sorted(restored_week) == [(f"song:{i}:course:4",) for i in (13, 15, 17)], restored_week
    if not state.get("paused"):
        assert query(w, "SELECT id FROM practice_event WHERE reward_week=? ORDER BY id", START + 2 * WEEK) == [
            tuple(row) for row in state["rec_plays"]]
        for week, raw in query(w, "SELECT week,rules FROM cycle WHERE week<=?", START + 2 * WEEK):
            rules = json.loads(raw)
            if week in (START + WEEK, START + 2 * WEEK):
                assert rules.pop("weekly_bond")["version"] == "makina.weekly-bond/1.0.0"
                [(later,)] = query(w, "SELECT coalesce(sum(bond),0) FROM reward WHERE week=?", week)
                print("Closed by old code", (week - START) // WEEK, "bond", later)
                assert later == 2
            assert rules == state["frozen"][str(week)]
    assert query(w, "SELECT count(*) FROM personal_memory WHERE chart='song:9:course:4'")[0][0] > 0
    assert query(w, "SELECT count(*) FROM makina_review WHERE kind='week'")[0][0] > 0
    frozen = economy(w)
    execute(w, "settle")
    execute(w, "settle")
    assert frozen == economy(w)
    print("Restored week", charts, "bond", bond, "two extra settlements unchanged")


def economy(w):
    assert not query(w, """SELECT week FROM weekly_reward_opportunity GROUP BY week
                           HAVING count(slot)>12 OR count(slot)<>count(DISTINCT slot)
                              OR count(*)<>count(DISTINCT chart) OR sum(growth)>100""")
    assert not query(w, """SELECT week FROM reward GROUP BY week HAVING sum(bond)>4
                     OR sum(CASE WHEN kind NOT IN ('WeeklyExtra','GoalReward') THEN exp ELSE 0 END)>100
                     OR sum(CASE WHEN kind NOT IN ('WeeklyExtra','GoalReward') THEN sand ELSE 0 END)>80
                     OR sum(CASE WHEN kind='GoalReward' THEN exp ELSE 0 END)>100
                     OR sum(CASE WHEN kind='GoalReward' THEN sand ELSE 0 END)>100""")
    rows = {}
    for name, statement in (
        ("rewards", "SELECT id,week,entitlement,exp,sand,bond FROM reward ORDER BY id"),
        ("cost", "SELECT item_id,price FROM purchase ORDER BY id"),
        ("inventory", "SELECT item_id,source_reference FROM inventory_entitlement ORDER BY item_id"),
        ("plays", "SELECT id,event_key,kind,reward_week FROM practice_event ORDER BY id"),
    ):
        rows[name] = [list(row) for row in query(w, statement)]
    sums = [sum(r[i] for r in rows["rewards"]) for i in (3, 4, 5)]
    assert query(w, "SELECT exp,sand,bond FROM profile") == [tuple(sums)]
    net = sums[1] - sum(row[1] for row in rows["cost"])
    assert net >= 0
    rows["assets"] = [*sums, net]
    return rows


def audit_projection(w, backend):
    from da2.ops.growth_upgrade import INDEXES, TABLES
    from taiko_bot.makina.progress_index import audit, update

    before = economy(w)
    player = w.fx.player
    with w.engine.ledger.transaction() as connection:
        if backend == "sqlite":
            assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            assert not connection.execute("PRAGMA foreign_key_check").fetchall()
            tables = {r[0] for r in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            assert set(TABLES).issubset(tables)
            indexes = {r[0] for r in connection.execute("SELECT name FROM sqlite_master WHERE type='index'")}
            assert set(INDEXES).issubset(indexes), sorted(set(INDEXES) - indexes)
            assert [r[2] for r in connection.execute("PRAGMA index_info(practice_event_revision)")] == [
                "player", "event_key"]
            assert any(r[1] == "practice_event_revision" and r[4] for r in
                       connection.execute("PRAGMA index_list(practice_event)"))
        assert audit(connection, player, w.engine.rules, deep=True)
        connection.execute("DELETE FROM makina_progress WHERE player=?", (player,))
        assert not audit(connection, player, w.engine.rules)
        update(connection, player, w.engine.rules, rebuild=True)
        assert audit(connection, player, w.engine.rules, deep=True)
    assert before == economy(w)
    print("Deep progress audit, rebuild and economic reconciliation", backend)


def same_run_isolation(work, w, target, backend):
    """A second player in the same business run cannot act on the first one's IDs."""
    player, actor = "10002", "onebot_v11:100001"
    if backend == "postgres":
        from taiko_bot.runtime.player.center.bot_binding_mutation import mutate_bot_binding
        mutate_bot_binding(actor, "upsert", value=player, source="wahlap", connection_factory=forbid)
    root = work / ("second-" + backend)
    root.mkdir()
    other = World.__new__(World)
    other.fx = NativeFixture(root, player)
    other.fx.actor = actor
    other.fx.state.records = [(1, actor, player, 1, 1, "wahlap", 0)]
    other.path, other.engine, other.now, other.rows = w.path, w.engine, w.now + 240, [w.rows[0]]
    other.publish(other.now - 60)

    def protected():
        tables = ("practice_target", "practice_checklist", "personal_memory", "profile", "reward", "purchase",
                  "equipped_item", "equipped_title", "inventory_entitlement", "practice_event", "makina_setting")
        return {t: sorted(query(w, f"SELECT * FROM {t} WHERE player=?", w.fx.player), key=str) for t in tables}

    before = protected()
    assert before["reward"] and before["practice_checklist"] and before["personal_memory"]
    say(other, "", f"加入清单 目标 {target}", "取消收藏 1", "加入清单 回忆 1", "装备 305", "背包")
    assert query(w, "SELECT exp,sand,bond FROM profile WHERE player=?", player) == [(0, 0, 0)]
    for table in ("practice_target", "practice_checklist", "purchase", "equipped_item", "reward", "practice_event"):
        assert not query(w, f"SELECT 1 FROM {table} WHERE player=?", player), table
    assert before == protected()
    print("Second player rejected foreign checklist, memory, equipment and reward use", backend)


def run(work, phase, backend):
    path = work / (backend + ".json")
    w, state = resume(work / backend, path, phase, backend)
    if phase == "baseline":
        old_account(w)
    elif phase == "candidate":
        candidate(w, state)
    elif phase == "rollback":
        legacy_reader(w, state, backend)
    elif phase == "restored":
        restored(w, state)
    else:
        raise ValueError(phase)
    after = economy(w)
    for field in ("rewards", "cost", "inventory", "plays"):
        assert all(row in after[field] for row in state.get("economy", {}).get(field, [])), field
    state.update(time=w.now, rows=w.rows, head=w.fx.publication["commitId"], economy=after)
    path.write_text(json.dumps(state))
    assert w.path.exists() == (backend == "sqlite")
    print(phase, backend, "balances (exp, gross sand, bond, net sand)", after["assets"],
          "reward / event / inventory", *(len(after[field]) for field in ("rewards", "plays", "inventory")))
    if phase == "restored":
        audit_projection(w, backend)
        same_run_isolation(work, w, state["new_target"][0], backend)
