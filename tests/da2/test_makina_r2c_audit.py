"""PostgreSQL counterexamples using independent native QQ / OneBot leases."""
from concurrent.futures import ThreadPoolExecutor
import json
import os

import pytest
from test_growth_postgres import _reject_legacy, db, world  # noqa: F401

# Cases replace the catalog with different sets of courses. A previous
# player's score rows must never be visible to the catalog loader.
pytestmark = [pytest.mark.usefixtures("score_contracts", "empty_score_database"), pytest.mark.skipif(
    not os.getenv("DA2_TEST_SOCKET"), reason="requires private DA2 test cluster")]

ONE = "onebot_v11:100000"
QQ = "qq_official:another_synthetic_user"
PB = "song:2:course:4"
FREE = "song:3:course:4"


def bind(w, actor, action="upsert"):
    from taiko_bot.runtime.player.center.bot_binding_mutation import mutate_bot_binding
    mutate_bot_binding(actor, action, value=w.fx.player, source=w.fx.source, force_last=True,
                       connection_factory=_reject_legacy)


def settle(w, actor=ONE):
    with w.fx.reader.grant(actor) as grant:
        return w.engine.execute(grant, "settle", now=w.now, validate=grant.verify)


def sql(w, statement, *args):
    with w.engine.ledger.snapshot() as tx:
        return [tuple(row) for row in tx.execute(statement, args)]


def begin(world, source="wahlap"):
    from taiko_bot.makina.release_calendar import ANCHOR
    w = world(source)
    w.now = ANCHOR + 1000
    w.publish(w.now - 20)
    assert settle(w)["settled"] == 0
    return w


def publish(w, *ids, score=None, count=None):
    from experience import iso
    w.now += 300
    for i in ids:
        row = w.rows[i-1]
        plays = row["stage_cnt"] + 1 if count is None else count
        row.update(stage_cnt=plays, high_score=score or row["high_score"], update_datetime=iso(w.now - 12))
    w.publish(w.now - 5)


@pytest.mark.parametrize("source", ["wahlap", "hiroba"])
def test_self_practice_all_five_courses_use_one_publication_and_five_slots(world, source):
    from experience import iso
    from taiko_bot.makina.release_calendar import ANCHOR
    levels = {i: i * 2 for i in range(1, 6)}
    w = world(source, self_selected=True, levels=levels)
    w.now = ANCHOR + 1000
    w.rows = [dict(song_no=1, level=level, stage_cnt=8, high_score=820000, best_score_rank=4,
                   clear_cnt=1, full_combo_cnt=0, dondaful_combo_cnt=0, crown='silver',
                   update_datetime=iso(w.now - 800)) for level in levels]
    w.publish(w.now - 20)
    assert settle(w)['settled'] == 0
    for row in w.rows:
        row.update(full_combo_cnt=1, best_score_rank=5, crown='gold')
    publish(w, *levels, score=960000)
    assert settle(w)['settled'] == 5
    assert settle(w)['settled'] == 0
    assert not sql(w, "SELECT id FROM practice_target")
    assert not sql(w, "SELECT id FROM reward WHERE kind='GoalReward'")
    assert sql(w, "SELECT COUNT(slot),SUM(growth) FROM weekly_reward_opportunity") == [(5, 41)]
    for kind in ('play', 'growth-pb', 'growth-crown', 'growth-flag'):
        assert sql(w, "SELECT chart,target_id,reward_week,occurred_at FROM practice_event "
                      "WHERE kind=? ORDER BY chart", kind) == [
            (f'song:1:course:{level}', None, ANCHOR, w.now - 12 if source == 'wahlap' else None)
            for level in levels]
    publish(w, *levels)
    assert settle(w)['settled'] == 5
    assert sql(w, "SELECT COUNT(slot),SUM(growth) FROM weekly_reward_opportunity") == [(5, 41)]
    assert sql(w, "SELECT COUNT(*) FROM practice_event WHERE kind='play'") == [(10,)]


@pytest.mark.parametrize("actor", [ONE, QQ])
@pytest.mark.parametrize("observed,removed", [(True, True), (False, True), (True, False), (False, False)])
def test_a_new_binding_must_not_reset_known_account_chart_floors(world, actor, observed, removed):
    w = begin(world)
    old = w.rows
    w.rows = [row.copy() for row in old if not removed or row["song_no"] not in (2, 3)]
    if not removed:
        for row in w.rows[1:3]:
            row.update(stage_cnt=0, clear_cnt=0, high_score=0, best_score_rank=0)
    publish(w)
    if observed:
        assert settle(w)["settled"] == 0
    if actor == ONE:
        bind(w, actor, "remove")
    bind(w, actor)
    assert settle(w, actor)["settled"] == 0
    w.rows = [row.copy() for row in old]
    publish(w, 2, 3, count=1, score=875000)
    settle(w, actor)
    claims = sql(w, "SELECT chart,kind FROM practice_event ORDER BY id")
    print("rebinding after deletion", actor, claims, sql(w, "SELECT exp,sand,bond FROM reward"))
    assert not claims
    assert not sql(w, "SELECT * FROM weekly_reward_opportunity")
    publish(w, 2, 3, count=8, score=875000)
    assert settle(w, actor)["settled"] == 0
    publish(w, 2, 3, count=9, score=894000)
    assert settle(w, actor)["settled"] == 2
    assert sql(w, "SELECT count(slot) FROM weekly_reward_opportunity") == [(2,)]
    assert not sql(w, "SELECT id FROM practice_event WHERE kind IN ('growth-flag','growth-crown','goal','gold')")


@pytest.mark.parametrize("order", ["one", "qq", "race"])
@pytest.mark.parametrize("source", ["wahlap", "hiroba"])
def test_two_bindings_same_publication_exactly_one_slot_and_original_goal(world, order, source):
    from taiko_bot.makina.progress_index import audit

    w = begin(world, source)
    bind(w, QQ)
    assert settle(w, QQ)["settled"] == 0
    before = {actor: w.fx.provider.native_binding(actor).observation for actor in (ONE, QQ)}
    assert before[ONE] != before[QQ]
    for points in (910000, 950000):
        publish(w, 2, 3, score=points)
        if order == "race":
            with ThreadPoolExecutor(max_workers=4) as workers:
                list(workers.map(lambda actor: settle(w, actor), [QQ, ONE, ONE, QQ]))
        else:
            for actor in ((QQ, ONE) if order == "qq" else (ONE, QQ)):
                settle(w, actor)
    rows = sql(w, "SELECT chart,kind,count(*) FROM practice_event GROUP BY chart,kind ORDER BY 1,2")
    print(source, order, rows, sql(w, "SELECT kind,exp,sand,bond FROM reward ORDER BY id"))
    counts = {(chart, kind): count for chart, kind, count in rows}
    assert {k for k, _ in counts} == {PB, FREE}
    assert counts[PB, "play"] == counts[FREE, "play"] == 2
    assert counts[PB, "growth-pb"] == counts[FREE, "growth-pb"] == 2
    assert counts[PB, "goal"] == 2 and counts[PB, "gold"] == 1
    assert not any(counts.get((FREE, kind)) for kind in ("goal", "gold"))
    assert sql(w, "SELECT chart,count(slot) FROM weekly_reward_opportunity GROUP BY chart ORDER BY chart") == [
        (PB, 1), (FREE, 1)]
    rewards = sql(w, "SELECT reference FROM reward WHERE kind='GoalReward' ORDER BY id")
    assert [json.loads(row[0])["grade"] for row in rewards] == ["pass", "gold"]
    for (detail,) in sql(w, "SELECT detail FROM practice_event WHERE target_id IS NOT NULL"):
        assert json.loads(detail)["current_observation"]["binding"] == before[ONE]
    with w.engine.ledger.snapshot() as tx:
        assert audit(tx, w.fx.player, w.engine.rules, deep=True)


@pytest.mark.parametrize("removed", [True, False])
def test_specialist_signed_on_a_removed_or_zeroed_chart_cannot_override_the_floor(world, removed):
    w = begin(world)
    from test_r2b_goals import specialist

    old = w.rows
    w.rows = [r.copy() for r in old if not removed or r['song_no'] != 3]
    if not removed:
        w.rows[2].update(stage_cnt=0, clear_cnt=0, high_score=0, best_score_rank=0)
    publish(w)
    bind(w, QQ)
    w.fx.actor = QQ
    w.fx.offer([dict(specialist(3), actionId="new-training")])
    w.deliver()
    with w.fx.reader.grant(QQ) as grant:
        w.engine.sync_sheet_delivery(grant, now=w.now)
    w.rows = old
    publish(w, 3, score=915000, count=1)
    assert settle(w, QQ)["settled"] == 0
    assert not sql(w, "SELECT 1 FROM practice_target WHERE json_extract(spec,'$.chart')=?", FREE)
    assert not sql(w, "SELECT 1 FROM practice_event")
    assert not sql(w, "SELECT 1 FROM reward")


def test_shared_chart_with_different_recommendations_retains_both_receipts(world):
    w = begin(world)
    from test_r2b_goals import crown

    bind(w, QQ)
    publish(w, 2, score=910000)
    settle(w)
    settle(w, QQ)
    w.fx.actor = QQ
    w.fx.offer([dict(crown(2), actionId="different-fc")])
    w.deliver()
    settle(w, QQ)
    w.rows[1].update(full_combo_cnt=1, best_score_rank=5, crown="gold")
    publish(w, 2, score=951000)
    settle(w, QQ)
    assert not sql(w, "SELECT id FROM practice_event WHERE kind='gold'")
    for actor in (ONE, QQ, ONE):
        settle(w, actor)
    assert sql(w, "SELECT count(*) FROM practice_event WHERE kind='play'") == [(2,)]
    assert sql(w, "SELECT count(slot) FROM weekly_reward_opportunity") == [(1,)]
    found = [(kind, json.loads(spec)["category"], json.loads(detail)["current_observation"]["binding"])
             for kind, spec, detail in sql(w, "SELECT kind,spec,detail FROM practice_event "
                                             "WHERE kind IN ('gold','goal') ORDER BY id")]
    assert ("gold", "score_growth", w.fx.provider.native_binding(ONE).observation) in found
    assert ("goal", "crown", w.fx.provider.native_binding(QQ).observation) in found
    assert sum(kind == "gold" for kind, _, _ in found) == 1


def test_catalog_catchup_cannot_create_a_fresh_empty_baseline(world, db):  # noqa: F811
    """A submitted row missing from chart_score is not proof of an unseen chart."""
    from da2.slim import catalog
    from experience import iso
    from test_native import action
    from taiko_bot.makina import evidence
    from taiko_bot.makina.release_calendar import ANCHOR
    w = world(self_selected=True, catalog_size=2)
    w.now = ANCHOR + 600
    w.rows = [dict(song_no=3, level=4, stage_cnt=1, high_score=920000, best_score_rank=5, clear_cnt=1,
                   full_combo_cnt=0, dondaful_combo_cnt=0, crown='silver', update_datetime=iso(w.now - 30))]
    w.publish(w.now - 10)
    assert not w.fx.current['songs']
    assert not settle(w)['settled']
    conn, run = db
    with conn, conn.cursor() as cur:
        songs, raw = catalog.catalogue_rows(cur)
        added = dict(id=3, song_name='合成曲 3', level_4=6, shelf_status=0)
        catalog.upsert(cur, [*songs, added], raw_songs=[*raw, added])
        cur.execute("UPDATE catalog.release SET revision=%s WHERE run_id=%s", (catalog.core_revision(cur), run))
        assert cur.rowcount == 1
    w.now += 30
    with w.fx.reader.grant(ONE) as grant:
        assert FREE in grant.eligible
        assert not grant.current['songs']
        assert evidence.capture_many(grant, [FREE])[FREE]['state'] == 'ambiguous'
    w.fx.offer([action(3)])
    w.deliver()
    assert not settle(w)['settled']
    assert not sql(w, 'SELECT id FROM practice_target')
    publish(w)
    assert w.fx.current['songs'][0]['high_score'] == 920000
    assert not settle(w)['settled']
    assert not sql(w, 'SELECT id FROM practice_event')
    assert not sql(w, 'SELECT id FROM reward')
    publish(w, 1, score=930000)
    assert settle(w)['settled'] == 1
    assert sql(w, 'SELECT chart,kind,target_id FROM practice_event ORDER BY id') == [
        (FREE, 'play', None), (FREE, 'growth-pb', None)]
