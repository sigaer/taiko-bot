"""Opt-in four-week playback under a run-scoped PostgreSQL role."""
from statistics import median
from time import perf_counter

import pytest

from test_growth_postgres import db, world, execute  # noqa: F401
from test_makina_r2_cost import SPEC

pytestmark = pytest.mark.usefixtures("score_contracts", "empty_score_database")


def seed(w, conn, run, count, week, distinct, revised):
    with conn, conn.cursor() as cur:
        cur.execute("""INSERT INTO growth.practice_event(id,run_id,player,chart,kind,event_key,publication,
                grade,occurred_at,reward_week,spec,detail,observed_at)
                SELECT -n,%s,%s,'song:2:course:4','play','qa/'||n,'old/'||n,'A',
                       %s+CASE WHEN %s THEN n ELSE 0 END,%s,%s,'{}',%s+n FROM generate_series(1,%s) AS n""",
                    (run, w.fx.player, week, distinct, week, SPEC, week, count))
        if revised:
            cur.execute("""INSERT INTO growth.practice_event(id,run_id,player,chart,kind,event_key,publication,
                    grade,reward_week,spec,detail,observed_at)
                    VALUES (1,%s,%s,'song:2:course:4','correction','revision/-4','rev','B',NULL,'{}','{}',%s)""",
                        (run, w.fx.player, week + count))
        cur.execute("ANALYZE growth.practice_event")


@pytest.mark.parametrize('distinct,revised', [(False, False), (True, False), (False, True), (True, True)])
def test_cost(db, world, distinct, revised):
    from taiko_bot.makina import habits
    from taiko_bot.makina.release_calendar import ANCHOR, WEEK

    w = world(self_selected=True)
    w.now = ANCHOR + 3 * WEEK + 600
    w.publish(w.now - 10)
    assert execute(w)['settled'] == 0
    count = 30000
    seed(w, *db, count, ANCHOR, distinct, revised)
    expected = count - int(revised) if distinct else 1
    with w.engine.ledger.snapshot() as tx:
        for label, now, records in (('inside', w.now, expected), ('outside', w.now + WEEK, 0)):
            times = []
            for _ in range(8):
                start = perf_counter()
                result = habits.read(tx, w.fx.player, now)
                times.append((perf_counter() - start) * 1000)
                assert result == habits.Habits(True, records, int(records > 0))
            print('R2C_HABITS', label, 'distinct' if distinct else 'same', revised,
                  round(median(times[1:]), 2), round(max(times[1:]), 2), flush=True)
