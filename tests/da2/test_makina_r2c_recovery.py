"""Interrupted SLIM history with real role checks, transactions and native receipt reads."""
from concurrent.futures import ThreadPoolExecutor
import json
import os

import pytest
from test_growth_postgres import db, execute, world  # noqa: F401

pytestmark = [pytest.mark.usefixtures('score_contracts'), pytest.mark.skipif(
    not os.getenv('DA2_TEST_SOCKET'), reason='requires private DA2 test cluster')]


def start(world, source):
    from experience import iso
    from taiko_bot.makina.release_calendar import ANCHOR

    w = world(source, self_selected=True)
    w.now = ANCHOR + 600
    w.rows = [dict(song_no=i, level=4, stage_cnt=8, high_score=820000, best_score_rank=4, clear_cnt=1,
                   full_combo_cnt=0, dondaful_combo_cnt=0, crown='silver', update_datetime=iso(w.now - 300))
              for i in (1, 2, 3)]
    w.publish(w.now - 20)
    assert execute(w)['settled'] == 0
    return w


def advance(w, number=0, score=880000, *, seconds=300):
    from experience import iso
    w.now += seconds
    if number:
        row = w.rows[number - 1]
        row.update(stage_cnt=row['stage_cnt'] + 1, high_score=score, update_datetime=iso(w.now - 15))
        if w.fx.source == 'wahlap':
            row.update(highscore_datetime=iso(w.now - 15))
    w.publish(w.now - 5)
    return w.fx.publication['commitId']


def interrupt(patch, key):
    from taiko_store.reader import ScoreReadView
    parent = ScoreReadView.parent

    def unavailable(view, **kwargs):
        if view.manifest['previousCommitId'] == key:
            raise FileNotFoundError(key)
        return parent(view, **kwargs)
    patch.setattr(ScoreReadView, 'parent', unavailable)


def state(tx):
    return json.loads(tx.execute('SELECT value FROM makina_setting WHERE name LIKE ?', ('practice.anchor.%',)).fetchone()[0])


@pytest.mark.parametrize('source', ['wahlap', 'hiroba'])
def test_reopen_scoped_checkpoint_and_restore_old_plays_once(world, monkeypatch, source):  # noqa: F811
    from taiko_bot.makina import progress_index
    from taiko_bot.makina.release_calendar import ANCHOR, WEEK
    from taiko_store.publication import PublicationError

    w = start(world, source)
    key = advance(w, 1)
    end = advance(w, 2)
    with monkeypatch.context() as hidden:
        interrupt(hidden, key)
        assert execute(w)['settled'] == 0
        with w.fx.reader.grant(w.fx.actor) as grant, w.engine.ledger.snapshot() as tx:
            checkpoint, = state(tx)['pending']
            sequence, pub, sha = checkpoint['end']
            assert pub == end
            assert sequence == grant.sequence and sha == grant.score_object
            assert not tx.execute('SELECT 1 FROM reward').fetchall()
        advance(w, seconds=WEEK)
        execute(w)
        advance(w, 3)
        assert execute(w)['settled'] == 1
    advance(w)
    with w.fx.reader.grant(w.fx.actor) as grant:
        pinned = grant._view.checkpoint(sequence, pub, sha, max_metadata_bytes=1 << 20)
        assert pinned.publication == dict(sequence=sequence, commitId=pub)
        assert pinned.parent(max_metadata_bytes=1 << 20).publication['commitId'] == key
        for values in ((sequence - 1, pub, sha), (sequence, key, sha), (sequence, pub, 'f' * 64),
                       (sequence, '../bad', sha), (True, pub, sha)):
            with pytest.raises(PublicationError):
                grant._view.checkpoint(*values, max_metadata_bytes=1 << 20)
    with pytest.raises(PublicationError):
        pinned.current_raw()
    with ThreadPoolExecutor(max_workers=3) as workers:
        states = list(workers.map(lambda _: execute(w), range(3)))
    assert sorted(s['settled'] for s in states) == [0, 0, 2]
    with w.engine.ledger.snapshot() as tx:
        assert 'pending' not in state(tx)
        assert tx.execute("SELECT COUNT(*) FROM practice_event WHERE kind='play'").fetchone()[0] == 3
        assert tx.execute("SELECT week,COUNT(slot) FROM weekly_reward_opportunity GROUP BY week ORDER BY week"
                          ).fetchall() == [(ANCHOR, 2), (ANCHOR + WEEK, 1)]
        assert tx.execute("SELECT week,exp FROM reward WHERE entitlement='continuous/weekly/two_weeks'"
                          ).fetchall() == [(ANCHOR + WEEK, 5)]
        assert progress_index.audit(tx, w.fx.player, w.engine.rules, deep=True)


@pytest.mark.parametrize('source', ['wahlap', 'hiroba'])
def test_refine_unknown_week_then_grade_from_the_delivered_baseline(world, monkeypatch, source):  # noqa: F811
    from test_native import action
    from taiko_bot.makina import progress_index
    from taiko_bot.makina.native import NativeGrant
    from taiko_bot.makina.release_calendar import ANCHOR, WEEK

    w = start(world, source)
    w.fx.offer([action(1)])
    w.deliver()
    execute(w)
    advance(w)
    execute(w)
    advance(w, 1, 910000)
    key = advance(w, 1, 960000, seconds=WEEK)
    advance(w)
    with monkeypatch.context() as hidden:
        interrupt(hidden, key)
        hidden.setattr(NativeGrant, 'evidence_series', lambda *args, **kw: None)
        execute(w)
        with w.engine.ledger.snapshot() as tx:
            before = [(number, raw) for number, raw, spec in tx.execute(
                "SELECT id,detail,spec FROM practice_event WHERE kind='goal' AND reward_week IS NULL")
                if json.loads(spec)['category'] == 'score_growth']
            assert len(before) == 1
            assert not tx.execute("SELECT 1 FROM reward WHERE kind='GoalReward'").fetchone()
    advance(w)
    for _ in range(3):
        execute(w)
    with w.engine.ledger.snapshot() as tx:
        assert tx.execute('SELECT id,detail FROM practice_event WHERE id=?', (before[0][0],)).fetchall() == before
        assert tx.execute("SELECT COUNT(*) FROM practice_event WHERE kind='play'").fetchone()[0] == 2
        assert tx.execute('SELECT COUNT(*) FROM practice_evidence_gap').fetchone()[0] == 0
        assert 'pending' not in state(tx)
        expected = [(ANCHOR, 6, 6)]
        if source == 'wahlap':
            expected += [(ANCHOR + WEEK, 4, 4)]
        assert tx.execute("SELECT week,exp,sand FROM reward WHERE kind='GoalReward' ORDER BY week").fetchall() == expected
        assert progress_index.audit(tx, w.fx.player, w.engine.rules, deep=True)


@pytest.mark.parametrize('early_gold,paid_upgrade', [(True, True), (False, True), (True, False)])
@pytest.mark.parametrize('source', ['wahlap', 'hiroba'])
def test_gold_can_move_earlier_without_paying_twice(world, monkeypatch, early_gold, paid_upgrade, source):  # noqa: F811
    from test_native import action
    from taiko_bot.makina import goal_rewards, progress_index
    from taiko_bot.makina.native import NativeGrant
    from taiko_bot.makina.release_calendar import ANCHOR, WEEK

    w = start(world, source)
    w.fx.offer([action(1)])
    w.deliver()
    execute(w)
    advance(w)
    execute(w)
    w.rows[0].update(best_score_rank=7 if early_gold else 5)
    advance(w, 1, 960000 if early_gold else 910000)
    w.rows[0].update(best_score_rank=5)
    key = advance(w, 1, 910000, seconds=WEEK)
    advance(w)
    query = "SELECT week,exp,sand FROM reward WHERE kind='GoalReward' ORDER BY week"
    with monkeypatch.context() as hidden:
        interrupt(hidden, key)
        hidden.setattr(NativeGrant, 'evidence_series', lambda *args, **kw: None)
        execute(w)
        if paid_upgrade:
            # Hiroba requires both endpoints of this new gain in the later week.
            if source == 'hiroba':
                advance(w, seconds=WEEK)
                execute(w)
            w.rows[0].update(best_score_rank=7)
            advance(w, 1, 980000, seconds=300 if source == 'hiroba' else WEEK)
            execute(w)
        with w.engine.ledger.snapshot() as tx:
            later = [(ANCHOR + 2 * WEEK, 4, 4)] if paid_upgrade else []
            assert tx.execute(query).fetchall() == later
    advance(w)
    with ThreadPoolExecutor(max_workers=3) as workers:
        list(workers.map(lambda _: execute(w), range(3)))
    with w.engine.ledger.snapshot() as tx:
        first = 6 if paid_upgrade else 10
        assert tx.execute(query).fetchall() == [(ANCHOR, first, first), *later]
        assert bool(goal_rewards.progress(tx, w.fx.player, ANCHOR)['gold']) == early_gold
        assert bool(goal_rewards.progress(tx, w.fx.player, ANCHOR + 2 * WEEK)['gold']) == (paid_upgrade and not early_gold)
        assert progress_index.audit(tx, w.fx.player, w.engine.rules, deep=True)
