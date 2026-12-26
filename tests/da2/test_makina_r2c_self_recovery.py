"""Exercise the same recovery and reward rules against PostgreSQL and SLIM receipts."""
from contextlib import contextmanager
import json

import pytest
from test_growth_postgres import db, world  # noqa: F401

pytestmark = pytest.mark.usefixtures("score_contracts", "empty_score_database")


@pytest.fixture
def cases(world, monkeypatch):
    from test_r2c_self_recovery import SelfRecovery
    from test_r2c_target_scale import start
    from taiko_store.reader import ScoreReadView

    def setup(c, source, rows):
        c.w = world(source, self_selected=True)
        start(c, rows, score=820000)

    missing = set()
    parent = ScoreReadView.parent

    def interrupted(view, **kwargs):
        key = view.manifest['previousCommitId']
        if key in missing:
            raise FileNotFoundError(key)
        return parent(view, **kwargs)

    @contextmanager
    def hide(w):
        key = w.fx.publication['previousCommitId']
        missing.add(key)
        try:
            yield
        finally:
            missing.remove(key)

    monkeypatch.setattr(ScoreReadView, 'parent', interrupted)
    case = SelfRecovery()
    case.setup, case.hide = setup, hide
    yield case
    case.doCleanups()


@pytest.mark.parametrize('source,exact', [('wahlap', True), ('wahlap', False), ('hiroba', False)])
@pytest.mark.parametrize('order', ['continuous', 'single', 'both', 'earlier', 'later'])
def test_personal_best_uses_recovered_baseline(cases, source, exact, order):
    cases.compare(source, exact, order)


@pytest.mark.parametrize('source,exact', [('wahlap', True), ('wahlap', False), ('hiroba', False)])
@pytest.mark.parametrize('interrupted', [False, True])
def test_bond_uses_the_first_valid_play_in_the_same_week(cases, source, exact, interrupted):
    cases.same_week(source, exact, interrupted)


@pytest.mark.parametrize('source', ['wahlap', 'hiroba'])
@pytest.mark.parametrize('last', [1, 13])
def test_only_eligible_charts_can_advance_a_tier(cases, source, last):
    cases.fill(source, last)


@pytest.mark.parametrize('source', ['wahlap', 'hiroba'])
def test_paid_tiers_can_neither_be_revoked_nor_repeated(cases, source):
    cases.preserve(source)


@pytest.mark.parametrize('mode', ['continuous', 'recovered', 'paid', 'replayed'])
def test_the_original_slot_cannot_contribute_a_disproved_pb_direction(cases, mode):
    cases.directions(mode)


@pytest.mark.parametrize('training,crown', [(False, 'fc'), (True, 'fc'), (True, 'existing'), (True, 'perfect'),
                                             (True, 'two_fc')])
@pytest.mark.parametrize('interrupted', [False, True])
def test_refined_pb_and_crown_on_one_play(cases, training, crown, interrupted):
    cases.refined(training, crown, interrupted)


def historical_rows(db, player, week):
    from test_makina_r2_cost import _analyze, SPEC
    from test_r2c_self_recovery import CHART

    conn, run = db
    # Old-week rows beyond the slot's ID expose an accidental scan by
    # player and chart instead of the exact revision key. This isolated
    # store is read only for the rest of this test.
    with conn, conn.cursor() as cur:
        cur.execute("""INSERT INTO growth.practice_event(run_id,id,player,chart,kind,event_key,publication,
                       grade,occurred_at,spec,detail,observed_at,reward_week)
                       SELECT %s,1000+n,%s,%s,'play','qa/'||n,'old/'||n,'A',%s,%s,'{}',%s,%s
                       FROM generate_series(1,30000) AS n""", (run, player, CHART, week, SPEC, week, week))
    _analyze(conn)


def test_weekly_tiers_only_probe_current_slots_or_the_corrected_week(cases, db, monkeypatch):
    from test_makina_r2_cost import _read_cost, _touched
    from test_r2c_self_recovery import ANCHOR, THIRD
    from taiko_bot.makina import weekly_tiers

    c = cases.restored('wahlap', False, 'single')
    c.sync(*range(2, 13))
    c.ask()
    player = c.w.fx.player
    historical_rows(db, player, ANCHOR)
    with c.w.engine.ledger.snapshot() as tx, _read_cost(monkeypatch) as plans:
        old = weekly_tiers.read(tx, player, ANCHOR)
        updated = weekly_tiers.read(tx, player, THIRD)
    assert (old.used, old.verified, old.growth) == (1, 1, 8)
    assert (updated.used, updated.verified, updated.growth) == (12, 11, 91)
    costs = [r[0] for p in plans for r in _touched(p['Plan']) if r[2] == 'practice_event']
    assert costs and max(costs) < 500, costs


def test_repaired_bond_reads_the_same_play_without_scanning_prior_weeks(cases, db, monkeypatch):
    from test_makina_r2_cost import _read_cost, _touched
    from test_r2c_self_recovery import ANCHOR, WEEK
    from taiko_bot.makina import weekly_budget

    c = cases.refined(True, 'fc', True)
    player = c.w.fx.player
    rules = json.loads(c.scalar('SELECT rules FROM cycle WHERE week=?', ANCHOR))
    historical_rows(db, player, ANCHOR - WEEK)
    with c.w.engine.ledger.snapshot() as tx, _read_cost(monkeypatch) as plans:
        facts = weekly_budget.bond_week(tx, player, ANCHOR, rules, settle=True)
    assert facts.credited == {'replay', 'specialist', 'score_growth', 'crown'}
    costs = [r[0] for p in plans for r in _touched(p['Plan']) if r[2] == 'practice_event']
    assert costs and max(costs) < 500, costs
