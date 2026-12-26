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
