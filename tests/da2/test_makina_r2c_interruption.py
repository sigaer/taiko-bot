"""Recovery of distinct active goals from coincident native evidence gaps, on PostgreSQL."""
from concurrent.futures import ThreadPoolExecutor
import json
import os

import pytest
from test_growth_postgres import db, world  # noqa: F401
from test_makina_r2c_audit import ONE, QQ, bind, publish, settle, sql
from test_makina_r2c_recovery import advance, interrupt, start

pytestmark = [pytest.mark.usefixtures("score_contracts", "empty_score_database"), pytest.mark.skipif(
    not os.getenv("DA2_TEST_SOCKET"), reason="requires private DA2 test cluster")]


def offer(w, actor, card):
    w.fx.actor = actor
    w.fx.offer([card])
    w.deliver()
    settle(w, actor)


def awards(w):
    return sql(w, "SELECT week,SUM(exp),SUM(sand) FROM reward WHERE kind='GoalReward' "
               "GROUP BY week ORDER BY week")


def goals(w):
    from taiko_bot.makina import goal_rewards
    with w.engine.ledger.snapshot() as tx:
        return {row['target']: row['week'] for row in goal_rewards.facts(tx, w.fx.player)}


@pytest.mark.parametrize('source', ['wahlap', 'hiroba'])
@pytest.mark.parametrize('first', [ONE, QQ])
def test_concurrent_recovery_of_two_platforms_goals_for_the_same_chart(world, monkeypatch, source, first):
    from test_r2b_goals import crown, score
    from taiko_bot.makina import progress_index
    from taiko_bot.makina.native import NativeGrant
    from taiko_bot.makina.release_calendar import ANCHOR, WEEK

    w = start(world, source)
    bind(w, QQ)
    assert settle(w, QQ)['settled'] == 0
    offer(w, ONE, dict(score(1), actionId='pb-1'))
    advance(w)
    offer(w, QQ, dict(crown(1), actionId='fc-1'))
    score_id, crown_id = [key for key, spec in sql(w, 'SELECT id,spec FROM practice_target ORDER BY id')
                          if json.loads(spec)['category'] != 'replay']
    # The next clean capture is later than both deliveries, even for Hiroba.
    advance(w)
    for actor in (ONE, QQ):
        settle(w, actor)
    w.rows[0].update(best_score_rank=5, full_combo_cnt=1, crown='gold')
    key = advance(w, 1, 915000)
    advance(w, 1, 925000, seconds=WEEK)
    other = QQ if first == ONE else ONE
    with monkeypatch.context() as hidden:
        interrupt(hidden, key)
        hidden.setattr(NativeGrant, 'evidence_series', lambda *args, **kw: None)
        for actor in (first, other):
            settle(w, actor)
        assert goals(w) == {score_id: None, crown_id: None}
        assert not awards(w)
    advance(w)
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda actor: settle(w, actor), (other, first, first, other)))
    assert goals(w) == {score_id: ANCHOR, crown_id: ANCHOR}
    assert awards(w) == [(ANCHOR, 12, 12)]
    assert sql(w, "SELECT COUNT(*) FROM practice_event WHERE kind='play'") == [(2,)]
    weeks = [(ANCHOR, 1, 8)]
    if source == 'wahlap':
        weeks.append((ANCHOR + WEEK, 1, 8))
    assert sql(w, "SELECT week,slot,growth FROM weekly_reward_opportunity ORDER BY week") == weeks
    assert not sql(w, "SELECT chart FROM practice_evidence_gap")
    with w.engine.ledger.snapshot() as tx:
        assert progress_index.audit(tx, w.fx.player, w.engine.rules, deep=True)


@pytest.mark.parametrize('source', ['wahlap', 'hiroba'])
def test_recovered_higher_count_blocks_a_false_pass_on_the_ninth_attempt(world, monkeypatch, source):
    from test_r2b_goals import score
    from taiko_bot.makina import progress_index
    from taiko_bot.makina.native import NativeGrant
    from taiko_bot.makina.release_calendar import ANCHOR, WEEK

    w = start(world, source)
    offer(w, ONE, score(1))
    advance(w)
    settle(w)
    # The combination of a rollback to 8 and the missing publication
    # superficially matches a chart whose 9th attempt is just in front of us.
    w.rows[0].update(stage_cnt=11)
    key = advance(w, 1, 835000)
    w.rows[0].update(stage_cnt=7)
    advance(w, 1, 850000, seconds=WEEK)
    with monkeypatch.context() as hidden:
        interrupt(hidden, key)
        hidden.setattr(NativeGrant, 'evidence_series', lambda *args, **kw: None)
        assert settle(w)['settled'] == 0
        assert not awards(w)
    advance(w)
    settle(w)
    assert sql(w, "SELECT week,slot FROM weekly_reward_opportunity") == [(ANCHOR, 1)]
    assert not sql(w, "SELECT chart FROM practice_evidence_gap")
    for _ in range(4):
        advance(w, 1, 915000)
        settle(w)
        assert not awards(w)
        assert not goals(w)
        assert sql(w, "SELECT week,slot FROM weekly_reward_opportunity") == [(ANCHOR, 1)]
    advance(w, 1, 925000)
    assert settle(w)['settled'] == 1
    assert settle(w)['settled'] == 0
    assert sql(w, "SELECT week,slot FROM weekly_reward_opportunity ORDER BY week") == [
        (ANCHOR, 1), (ANCHOR + WEEK, 1)]
    assert sql(w, "SELECT COUNT(*) FROM practice_event WHERE kind='play'") == [(2,)]
    assert not awards(w)
    with w.engine.ledger.snapshot() as tx:
        assert progress_index.audit(tx, w.fx.player, w.engine.rules, deep=True)


@pytest.mark.parametrize('source', ['wahlap', 'hiroba'])
def test_new_grant_during_an_outage_recovers_only_adverse_evidence(world, monkeypatch, source):
    from taiko_bot.makina import progress_index
    from taiko_bot.makina.release_calendar import ANCHOR, WEEK

    w = start(world, source)
    w.rows[0].update(stage_cnt=11)
    key = advance(w, 1, 835000)
    w.rows[0].update(stage_cnt=7)
    advance(w, 1, 850000, seconds=WEEK)
    with monkeypatch.context() as hidden:
        interrupt(hidden, key)
        assert settle(w)['settled'] == 0
        bind(w, ONE, 'remove')
        bind(w, QQ)
        assert settle(w, QQ)['settled'] == 0
    advance(w, 1, 915000)
    assert settle(w, QQ)['settled'] == 0
    assert not sql(w, "SELECT 1 FROM practice_event")
    assert not sql(w, "SELECT 1 FROM reward")
    # A fresh pair above the original 12 is the new principal's own practice.
    w.rows[0].update(stage_cnt=11)
    advance(w, 1, 915000)
    assert settle(w, QQ)['settled'] == 0
    advance(w, 1, 925000)
    assert settle(w, QQ)['settled'] == 1
    assert settle(w, QQ)['settled'] == 0
    assert sql(w, "SELECT week,slot FROM weekly_reward_opportunity") == [(ANCHOR + WEEK, 1)]
    assert sql(w, "SELECT kind,target_id FROM practice_event ORDER BY id") == [
        ('play', None), ('growth-pb', None)]
    with w.engine.ledger.snapshot() as tx:
        assert progress_index.audit(tx, w.fx.player, w.engine.rules, deep=True)


@pytest.mark.parametrize('source', ['wahlap', 'hiroba'])
@pytest.mark.parametrize('actor,stamp', [(ONE, 915000), (QQ, 875000)])
def test_new_target_and_self_practice_must_both_wait_for_an_honest_gain(world, monkeypatch, source, actor, stamp):
    from test_r2b_goals import score
    from taiko_bot.makina import progress_index
    from taiko_bot.makina.release_calendar import ANCHOR, WEEK

    w = start(world, source)
    publish(w, 1, 2, count=12, score=835000)
    key = w.fx.publication['commitId']
    publish(w, 1, 2, count=8, score=850000)
    with monkeypatch.context() as hidden:
        interrupt(hidden, key)
        assert settle(w)['settled'] == 0
        if actor != ONE:
            bind(w, ONE, 'remove')
            bind(w, actor)
            assert settle(w, actor)['settled'] == 0
        offer(w, actor, dict(score(1), actionId='during'))
    # Recover on a fresh capture in a new week. For Hiroba, the left
    # endpoint of a new pair must itself be captured after delivery.
    advance(w, seconds=WEEK)
    settle(w, actor)
    weeks = [(ANCHOR, 2)] if actor == ONE else []
    slots = 'SELECT week,COUNT(slot) FROM weekly_reward_opportunity GROUP BY week ORDER BY week'
    assert sql(w, slots) == weeks
    for count in (9, 12):
        publish(w, 1, 2, count=count, score=stamp)
        assert settle(w, actor)['settled'] == 0
        assert not goals(w)
        assert not awards(w)
        assert sql(w, slots) == weeks
    # Repeating a score already seen at the reset proves only attendance.
    # Crossing both thresholds independently at 13 is a fresh gold.
    publish(w, 1, 2, count=13, score=stamp if stamp == 915000 else 959000)
    assert settle(w, actor)['settled'] == 2
    assert settle(w, actor)['settled'] == 0
    assert sql(w, slots) == [*weeks, (ANCHOR + WEEK, 2)]
    if stamp == 915000:
        assert not goals(w)
        assert not awards(w)
    else:
        assert list(goals(w).values()) == [ANCHOR + WEEK]
        assert awards(w) == [(ANCHOR + WEEK, 10, 10)]
    assert sql(w, "SELECT chart FROM practice_event WHERE kind='play' AND reward_week=? ORDER BY chart",
               ANCHOR + WEEK) == [('song:1:course:4',), ('song:2:course:4',)]
    with w.engine.ledger.snapshot() as tx:
        assert progress_index.audit(tx, w.fx.player, w.engine.rules, deep=True)


@pytest.mark.parametrize('source', ['wahlap', 'hiroba'])
def test_two_rebindings_and_restored_pages_must_precede_consumption(world, monkeypatch, source):
    from test_r2b_goals import score
    from taiko_bot.makina import progress_index
    from taiko_bot.makina.release_calendar import ANCHOR, WEEK

    w = start(world, source)
    publish(w, 1, count=12, score=835000)
    first = w.fx.publication['commitId']
    publish(w, 1, count=8, score=850000)
    with monkeypatch.context() as hidden:
        interrupt(hidden, first)
        assert settle(w, ONE)['settled'] == 0
        bind(w, ONE, 'remove')
        bind(w, QQ)
        assert settle(w, QQ)['settled'] == 0
        publish(w, 2, count=12, score=835000)
        second = w.fx.publication['commitId']
        publish(w, 2, count=8, score=850000)
        interrupt(hidden, second)
        assert settle(w, QQ)['settled'] == 0
        bind(w, QQ, 'remove')
        bind(w, ONE)
        assert settle(w, ONE)['settled'] == 0
        offer(w, ONE, score(1))
        advance(w, seconds=WEEK)
        assert settle(w)['settled'] == 0
    for count in (9, 12):
        publish(w, 1, 2, count=count, score=915000)
        settle(w)
        assert not awards(w)
        assert not goals(w)
        assert not sql(w, "SELECT 1 FROM practice_event")
        assert not sql(w, "SELECT 1 FROM reward")
    publish(w, 1, 2, count=13, score=915000)
    assert settle(w)['settled'] == 2
    assert not awards(w)
    assert not goals(w)
    assert sql(w, "SELECT week,COUNT(slot) FROM weekly_reward_opportunity GROUP BY week") == [(ANCHOR + WEEK, 2)]
    with w.engine.ledger.snapshot() as tx:
        assert progress_index.audit(tx, w.fx.player, w.engine.rules, deep=True)


@pytest.mark.parametrize('source', ['wahlap', 'hiroba'])
def test_restoring_a_displaced_goal_cursor_cannot_erase_a_proven_floor(world, monkeypatch, source):
    from test_r2b_goals import crown, score
    from taiko_bot.makina import goal_rewards, progress_index
    from taiko_bot.makina.native import NativeGrant
    from taiko_bot.makina.release_calendar import ANCHOR, WEEK

    w = start(world, source)
    bind(w, QQ)
    settle(w, QQ)
    offer(w, ONE, dict(crown(1), actionId='before-gap'))
    advance(w)
    settle(w, ONE)
    publish(w, 1, count=12, score=835000)
    key = w.fx.publication['commitId']
    publish(w, 1, count=8, score=850000)
    with monkeypatch.context() as hidden:
        interrupt(hidden, key)
        hidden.setattr(NativeGrant, 'evidence_series', lambda *args, **kw: None)
        settle(w, ONE)
        settle(w, QQ)
        offer(w, QQ, dict(score(1), actionId='during-gap'))
    advance(w, seconds=WEEK)
    settle(w, QQ)
    settle(w, ONE)
    for count in (9, 12, 13):
        publish(w, 1, count=count, score=915000)
        for actor in (QQ, ONE, QQ):
            settle(w, actor)
        assert not awards(w)
        assert not goals(w)
        assert sql(w, "SELECT COUNT(*) FROM practice_event WHERE kind='play'") == [(2 if count == 13 else 1,)]
    w.rows[0].update(full_combo_cnt=1, crown='gold')
    publish(w, 1, count=14, score=915000)
    settle(w, QQ)
    assert not goals(w)
    for actor in (ONE, QQ, ONE):
        settle(w, actor)
    crown_id, = [key for key, spec in sql(w, 'SELECT id,spec FROM practice_target')
                 if json.loads(spec)['category'] == 'crown' and json.loads(spec)['predicate']['kind'] == 'full_combo']
    assert goals(w) == {crown_id: ANCHOR + WEEK}
    assert awards(w) == [(ANCHOR + WEEK, 12, 12)]
    assert sql(w, "SELECT week,slot FROM weekly_reward_opportunity ORDER BY week") == [
        (ANCHOR, 1), (ANCHOR + WEEK, 1)]
    with w.engine.ledger.snapshot() as tx:
        fact, = goal_rewards.facts(tx, w.fx.player)
        assert (fact['target'], fact['level'], fact['gold']) == (crown_id, 'stretch', False)
        assert progress_index.audit(tx, w.fx.player, w.engine.rules, deep=True)


@pytest.mark.parametrize('source', ['wahlap', 'hiroba'])
@pytest.mark.parametrize('enrollment', ['before', 'during', 'after', 'ack-first'])
def test_revoke_then_restore_cannot_extend_a_streak_or_claim_the_disproved_gold(world, monkeypatch, source, enrollment):
    from test_r2b_goals import crown, score
    from taiko_bot.makina import growth_sync, practice_changes, practice_revision, progress_index
    from taiko_bot.makina.release_calendar import ANCHOR, WEEK
    from taiko_bot.makina.reward_weeks import week_start

    w = start(world, source)
    if enrollment == 'before':
        bind(w, QQ)
        assert settle(w, QQ)['settled'] == 0
    publish(w, 1, count=12, score=835000)
    key = w.fx.publication['commitId']
    publish(w, 1, count=8, score=850000)
    with monkeypatch.context() as hidden:
        interrupt(hidden, key)
        assert settle(w)['settled'] == 0
        offer(w, ONE, score(1))
        advance(w, seconds=WEEK)
        settle(w)
        publish(w, 1, count=9, score=959000)
        settle(w)
        assert awards(w) == [(ANCHOR + WEEK, 10, 10)]
        paid = sql(w, 'SELECT id,week,exp,sand,bond FROM reward ORDER BY id')
        bind(w, ONE, 'remove')
        if enrollment != 'before':
            bind(w, QQ)
        if enrollment == 'during':
            settle(w, QQ)
    advance(w)
    if enrollment == 'ack-first':
        # The read transaction initially sees no binding cursor. A
        # separate receipt transaction wins the writer before settlement.
        w.fx.actor = QQ
        w.fx.offer([crown(2)])
        w.deliver()
        with w.fx.reader.grant(QQ) as grant:
            with w.engine.ledger.snapshot() as tx:
                anchor = practice_changes.cursor(tx, grant)
                assert anchor is None
            prepared = practice_changes.prepare(grant, anchor, w.now)
            w.engine.sync_sheet_delivery(grant, now=w.now)
            with w.engine.ledger.transaction() as tx:
                assert practice_changes.cursor(tx, grant)
                current = growth_sync.cursor(tx, w.fx.player)
                growth_sync.synchronize(tx, grant, current, week_start(w.now), w.now, w.engine.rules,
                                        w.engine.policy, changes=prepared)
                grant.verify()
        assert sql(w, "SELECT COUNT(*) FROM makina_setting WHERE name LIKE ?", 'practice.anchor.%') == [(2,)]
    settle(w, QQ)
    assert not goals(w)
    advance(w, seconds=WEEK)
    settle(w, QQ)
    publish(w, 2, count=9, score=950000)
    settle(w, QQ)
    assert settle(w, QQ)['settled'] == 0
    assert set(paid) <= set(sql(w, 'SELECT id,week,exp,sand,bond FROM reward ORDER BY id'))
    assert awards(w) == [(ANCHOR + WEEK, 10, 10)]
    assert not goals(w)
    assert not sql(w, "SELECT week FROM reward WHERE entitlement='continuous/weekly/two_weeks'")
    active = [(ANCHOR,)] if enrollment == 'before' else []
    assert sql(w, "SELECT reward_week FROM practice_event e WHERE kind='play' AND " +
               practice_revision.current() + " ORDER BY reward_week") == [*active, (ANCHOR + 2 * WEEK,)]
    with w.engine.ledger.snapshot() as tx:
        assert progress_index.audit(tx, w.fx.player, w.engine.rules, deep=True)


@pytest.mark.parametrize('source', ['wahlap', 'hiroba'])
def test_new_binding_uses_a_known_drop_on_its_first_ack_while_history_is_still_missing(world, monkeypatch, source):
    from test_r2b_goals import score
    from taiko_bot.makina import progress_index
    from taiko_bot.makina.release_calendar import ANCHOR, WEEK

    w = start(world, source)
    publish(w, 1, count=12, score=835000)
    assert settle(w)['settled'] == 1
    key = advance(w, 2, 835000)
    publish(w, 1, count=8, score=850000)
    with monkeypatch.context() as hidden:
        interrupt(hidden, key)
        bind(w, ONE, 'remove')
        bind(w, QQ)
        w.fx.actor = QQ
        w.fx.offer([score(1)])
        w.deliver()
        with w.fx.reader.grant(QQ) as grant:
            w.engine.sync_sheet_delivery(grant, now=w.now)
        assert not sql(w, 'SELECT 1 FROM practice_target')
        assert settle(w, QQ)['settled'] == 0
        advance(w, seconds=WEEK)
        settle(w, QQ)
        publish(w, 1, count=9, score=915000)
        assert settle(w, QQ)['settled'] == 0
        assert not awards(w)
        assert sql(w, "SELECT week,slot FROM weekly_reward_opportunity") == [(ANCHOR, 1)]
    publish(w, 1, count=12, score=915000)
    assert settle(w, QQ)['settled'] == 0
    publish(w, 1, count=13, score=925000)
    assert settle(w, QQ)['settled'] == 1
    assert settle(w, QQ)['settled'] == 0
    assert sql(w, "SELECT week,slot FROM weekly_reward_opportunity ORDER BY week") == [
        (ANCHOR, 1), (ANCHOR + WEEK, 1)]
    assert not sql(w, 'SELECT 1 FROM practice_target')
    assert sql(w, 'SELECT COUNT(*) FROM practice_delivery_sync') == [(1,)]
    assert sql(w, "SELECT COUNT(*) FROM makina_setting WHERE name LIKE ?", 'practice.anchor.%') == [(2,)]
    with w.engine.ledger.snapshot() as tx:
        assert progress_index.audit(tx, w.fx.player, w.engine.rules, deep=True)


@pytest.mark.parametrize('source', ['wahlap', 'hiroba'])
def test_restoring_the_pb_with_a_different_binding_is_adverse_evidence_only(world, monkeypatch, source):
    from test_r2b_goals import score
    from taiko_bot.makina import progress_index
    from taiko_bot.makina.native import NativeGrant
    from taiko_bot.makina.release_calendar import ANCHOR, WEEK

    w = start(world, source)
    bind(w, QQ)
    settle(w, QQ)
    offer(w, ONE, score(1))
    target, = [key for key, spec in sql(w, 'SELECT id,spec FROM practice_target')
               if json.loads(spec)['category'] == 'score_growth']
    advance(w)
    settle(w)
    publish(w, 1, count=9, score=959000)
    key = w.fx.publication['commitId']
    w.now += WEEK
    publish(w, 1, count=10, score=915000)
    with monkeypatch.context() as hidden:
        interrupt(hidden, key)
        hidden.setattr(NativeGrant, 'evidence_series', lambda *args, **kw: None)
        settle(w)
        assert goals(w) == {target: None}
    advance(w)
    settle(w, QQ)
    assert not goals(w)
    assert not awards(w)
    assert sql(w, 'SELECT COUNT(*) FROM practice_evidence_gap') == [(1,)]
    for actor in (ONE, QQ, ONE):
        settle(w, actor)
    assert goals(w) == {target: ANCHOR}
    assert awards(w) == [(ANCHOR, 10, 10)]
    assert not sql(w, 'SELECT 1 FROM practice_evidence_gap')
    with w.engine.ledger.snapshot() as tx:
        assert progress_index.audit(tx, w.fx.player, w.engine.rules, deep=True)
