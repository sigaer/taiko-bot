"""Real synthetic SLIM publications, scoped growth transactions and prior receipts."""
from concurrent.futures import ThreadPoolExecutor
import json
import os

import pytest
from test_growth_postgres import db, world, execute  # noqa: F401

pytestmark = [pytest.mark.usefixtures('score_contracts'), pytest.mark.skipif(
    not os.getenv('DA2_TEST_SOCKET'), reason='requires private DA2 test cluster')]


@pytest.mark.parametrize('source', ['wahlap', 'hiroba'])
def test_independent_events_from_slim_history_and_concurrent_grants(world, source):  # noqa: F811
    from experience import iso
    from taiko_bot.makina import shared_experience
    from taiko_bot.makina.release_calendar import ANCHOR

    w = world(source)
    w.now = ANCHOR + 500
    w.publish(w.now - 30)
    assert execute(w)['settled'] == 0
    chart = 'song:3:course:4'
    for index in range(3):
        w.now += 900
        w.rows[2].update(stage_cnt=9+index, update_datetime=iso(w.now - 10),
                         high_score=830000 + index * 200, full_combo_cnt=1, crown='gold')
        w.publish(w.now - 2)
    with ThreadPoolExecutor(max_workers=3) as pool:
        states = list(pool.map(lambda _: execute(w, page_name='结算'), range(3)))
    assert sorted(result['settled'] for result in states) == [0, 0, 3]
    with w.fx.reader.grant(w.fx.actor) as grant, w.engine.ledger.snapshot() as tx:
        assert not tx.execute('SELECT 1 FROM practice_observation WHERE chart=?', (chart,)).fetchone()
        events = tx.execute('SELECT * FROM practice_event WHERE chart=? ORDER BY id', (chart,)).fetchall()
        assert [r['kind'] for r in events] == ['play', 'growth-pb', 'growth-crown', 'play', 'growth-pb',
                                               'play', 'growth-pb']
        assert all(r['target_id'] is None and json.loads(r['spec'])['origin'] == 'self' for r in events)
        assert all(r['reward_week'] == ANCHOR for r in events)
        assert all((r['occurred_at'] is None) == (source == 'hiroba') for r in events)
        assert not tx.execute("SELECT 1 FROM reward WHERE kind='GoalReward'").fetchone()
        assert tx.execute('SELECT chart,slot,growth FROM weekly_reward_opportunity').fetchall() == [(chart, 1, 8)]
        recent = shared_experience.recent(tx, grant, w.now)
        assert len(recent) == 3 and all(item.self_chosen for item in recent)
    assert execute(w)['settled'] == 0
    assert not w.path.exists()


def test_scattered_updates_do_not_replay_unrelated_hot_chart(world, db, monkeypatch):  # noqa: F811
    from experience import iso
    from test_makina_r2_cost import _analyze, _read_cost, _touched, SPEC
    from taiko_bot.makina import shared_experience_query as history
    from taiko_bot.makina.release_calendar import ANCHOR

    conn, run = db
    w = world(self_selected=True)
    w.now = ANCHOR + 500
    w.rows = [dict(song_no=i, level=4, high_score=820000, stage_cnt=8, best_score_rank=4,
                   clear_cnt=1, full_combo_cnt=0, dondaful_combo_cnt=0, crown='silver',
                   update_datetime=iso(w.now-200)) for i in range(3, 15)]
    w.publish(w.now-10)
    assert execute(w)['settled'] == 0
    for _ in range(2):
        w.now += 120
        for row in w.rows:
            row.update(stage_cnt=row['stage_cnt'] + 1, update_datetime=iso(w.now-30))
        w.publish(w.now-2)
        assert execute(w)['settled'] == 12
    # All old rows belong to a *different* chart. An outer-parameter
    # lookup can make PG walk these 30,000 rows once per changed song.
    with conn, conn.cursor() as cur:
        cur.execute("""INSERT INTO growth.practice_event(run_id,id,player,chart,kind,event_key,publication,
                       grade,occurred_at,spec,detail,observed_at)
                       SELECT %s,-n,%s,'song:2:course:4','play','qa/'||n,'old/'||n,'A',%s,%s,'{}',%s
                       FROM generate_series(1,30000) AS n""", (run, w.fx.player, ANCHOR, SPEC, ANCHOR))
    _analyze(conn)
    with w.fx.reader.grant(w.fx.actor) as grant, w.engine.ledger.snapshot() as tx, _read_cost(monkeypatch) as plans:
        rows = list(history.new_plays(tx, w.fx.player, 0))
        assert len(rows) == 24
        assert all(r['prior_detail'] is None for r in rows[:12])
        assert {r['chart']: r['prior_detail'] for r in rows[12:]} == {r['chart']: r['detail'] for r in rows[:12]}
        charts = {r['chart']: r['id'] for r in rows}
        actual = list(history.context(tx, grant, w.now, charts))
        assert {f.id for f in actual} == {r['id'] for r in rows}
    examined = [s[0] for p in plans for s in _touched(p['Plan']) if s[2] == 'practice_event']
    assert examined and max(examined) < 500, examined


def test_reduced_reader_never_indexes_history_and_still_fences_a_replaced_head(world, db, monkeypatch):  # noqa: F811
    from da2.slim import repository as slim
    from taiko_bot.makina.native import NativeReadError
    from taiko_store.publication import PublicationError, PublicationStore

    w = world()
    conn, _ = db
    previous = w.fx.publication['lastSnapshotKey']
    w.publish(w.now - 10)
    ordinary = PublicationStore(w.fx.userdata, w.fx.player)
    with ordinary.shared():
        complete = ordinary.reader()
        publication, raw = complete.publication, complete.current_raw()

    def no_history(*_):
        pytest.fail('A Makina grant enumerated every history entry')

    monkeypatch.setattr(slim, '_history_manifest', no_history)
    monkeypatch.setattr(slim, '_receipt_history', no_history)
    monkeypatch.setattr(slim, 'state_token', no_history)
    stored = slim._stored

    def keyed(cur, player, digest, key, column):
        assert player == w.fx.player and key == previous
        return stored(cur, player, digest, key, column)

    monkeypatch.setattr(slim, '_stored', keyed)
    ordinary.repository.current_only = True
    with pytest.raises(PublicationError, match='cannot publish'), ordinary.exclusive():
        pytest.fail('An incomplete manifest could replace current state')
    with pytest.raises(NativeReadError, match='changed'), w.fx.reader.grant(w.fx.actor) as grant:
        assert grant._view.publication == publication
        assert grant._view.current_raw() == raw
        assert set(grant._view.manifest['files']) == {'current'}
        assert grant._view.parent(max_metadata_bytes=1 << 20).current_raw()
        grant.verify()
        from taiko_bot.portfolio.acceptance import digest
        assert grant.fingerprint == digest(grant.current)
        # Deliberately bypass the protocol only in the synthetic, disposable database.
        with conn, conn.cursor() as cur:
            cur.execute('UPDATE da2_slim.score_source SET last_snapshot_key=%s WHERE id=%s',
                        (previous, w.fx.player))
        grant.verify()
        pytest.fail('The superseded head passed the live grant fence')


def test_delta_projection_is_not_a_complete_play_or_goal_receipt(world):  # noqa: F811
    from uuid import uuid4
    from da2.runtime import session
    from da2.slim import repository as slim
    from experience import iso
    from taiko_bot.makina import evidence, practice_changes
    from taiko_bot.makina.release_calendar import ANCHOR

    w = world()
    w.now = ANCHOR + 1200
    w.publish(w.now - 10)
    assert execute(w)['settled'] == 0
    old = w.fx.publication
    w.now += 300
    charts = ('song:2:course:4', 'song:3:course:4')
    with session('score') as cur:
        slim.write_delta(cur, w.fx.player, request_key='explicit-delta', commit_id=uuid4().hex,
                         sequence=old['sequence'] + 1, parent=old['commitId'], expected_base=old['lastSnapshotKey'],
                         rows=[dict(song_no=i, level=4, high_score=973000, stage_cnt=9,
                                    extra=dict(update_datetime=iso(w.now-10))) for i in (2, 3)],
                         source_updates=dict(meta=dict(w.fx.current['_meta'], synced_at=iso(w.now-5))))
    with w.fx.reader.grant(w.fx.actor) as grant:
        assert evidence.partial(grant)
        assert all(row['state'] == 'ambiguous' for row in evidence.capture_many(grant, charts).values())
    assert execute(w, page_name='结算')['settled'] == 0
    with w.fx.reader.grant(w.fx.actor) as grant, w.engine.ledger.snapshot() as tx:
        assert json.loads(practice_changes.cursor(tx, grant))['publication'] == old['commitId']
        assert not tx.execute('SELECT 1 FROM practice_event').fetchone()
        assert not tx.execute('SELECT 1 FROM weekly_reward_opportunity').fetchone()
    w.now += 600
    w.publish(w.now - 5)
    assert execute(w)['settled'] == 0
    w.now += 600
    w.rows[2].update(stage_cnt=9, high_score=852000, update_datetime=iso(w.now - 10))
    w.publish(w.now - 5)
    assert execute(w)['settled'] == 1
    with w.engine.ledger.snapshot() as tx:
        assert list(tx.execute('SELECT chart,kind FROM practice_event ORDER BY id')) == [
            (charts[1], 'play'), (charts[1], 'growth-pb')]
