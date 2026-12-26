"""Recovery at the achievement and grade boundaries through production PG roles."""
import pytest
from test_growth_postgres import db, world  # noqa: F401
from test_makina_r2c_equivalence import cases  # noqa: F401

pytestmark = pytest.mark.usefixtures('score_contracts', 'empty_score_database')


@pytest.mark.parametrize('mode', ['dropped', 'partial', 'legacy', 'stale'])
def test_restore_before_title_grant(cases, mode):
    from test_r2c_rebuild import chart_threshold
    chart_threshold(cases, 'wahlap', mode)


def test_restore_before_tier(cases):
    from test_r2c_rebuild import weekly_tiers
    weekly_tiers(cases, 'wahlap')


def test_restore_watch(cases):
    from test_r2c_rebuild import dropped_watch
    dropped_watch(cases, 'wahlap')


@pytest.mark.parametrize('source', ['wahlap', 'hiroba'])
def test_recheck_paid_gold(cases, source):
    from test_r2c_rebuild import missing_gold
    missing_gold(cases, source)


@pytest.mark.parametrize('one_chart', [True, False])
def test_uncached_chart_and_week_probe_are_indexed(world, db, monkeypatch, one_chart):  # noqa: F811
    """Neither a long-lived favourite nor many different old charts may cause a full history scan."""
    from test_growth_postgres import execute
    from test_makina_r2_cost import _analyze, _read_cost, _touched
    from taiko_bot.makina.progress_buckets import Buckets, Incomplete
    from taiko_bot.makina.release_calendar import ANCHOR, WEEK

    conn, run = db
    w = world(self_selected=True)
    w.now = ANCHOR + 600
    w.publish(w.now - 10)
    assert execute(w)['settled'] == 0
    player = w.fx.player
    # Index fixture only. No synthetic receipt is redeemed or displayed.
    with conn, conn.cursor() as cur:
        cur.execute("""INSERT INTO growth.practice_event(run_id,id,player,chart,kind,event_key,publication,
                       grade,occurred_at,reward_week,spec,detail,observed_at)
                       SELECT %s,-n,%s,'song:'||CASE WHEN %s THEN 2 ELSE n END||':course:4','play','qa/'||n,
                       'old/'||n,'A',%s,%s,'{}','{}',%s FROM generate_series(1,30000) AS n""",
                    (run, player, one_chart, ANCHOR, ANCHOR, ANCHOR))
    _analyze(conn)
    with w.engine.ledger.snapshot() as tx, _read_cost(monkeypatch) as plans:
        groups = Buckets(tx, player, dict(last_event=-1, last_reward=None, legacy=None))
        groups.load('chart', [f'song:{i}:course:4' for i in range(30001, 30101)])
        groups.load('week', [ANCHOR + WEEK])
        with pytest.raises(Incomplete):
            groups.load('chart', ['song:2:course:4'])
        with pytest.raises(Incomplete):
            groups.load('week', [ANCHOR])
    steps = [step for plan in plans for step in _touched(plan['Plan']) if step[2] == 'practice_event']
    print('R2C_PROGRESS_PROBES', one_chart, steps, flush=True)
    assert len(steps) >= 4 and max(step[0] for step in steps) < 500, steps
