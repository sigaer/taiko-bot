"""The production ledger sees the same retirement and new-delivery boundary."""
import pytest
from test_growth_postgres import db, world  # noqa: F401
from test_makina_r2c_equivalence import cases  # noqa: F401

pytestmark = pytest.mark.usefixtures("score_contracts", "empty_score_database")


@pytest.mark.parametrize('source', ['wahlap', 'hiroba'])
@pytest.mark.parametrize('mode', ['batch', 'gold', 'new-target'])
def test_early_and_current_practice_on_the_same_score(world, source, mode):
    from test_r2c_cutover import replay
    from test_r2c_practice import Practice
    c = Practice()
    c.w = world(source, self_selected=True)
    replay(c, mode)


@pytest.mark.parametrize('whole_year', [False, True])
def test_first_confirmed_sheet_owns_the_calendar(world, whole_year):
    from test_makina_r2c_audit import QQ, bind
    from test_r2c_cutover import recovered_origin
    from test_r2c_practice import Practice
    c = Practice()
    c.w = world('wahlap', self_selected=True)
    bind(c.w, QQ)
    recovered_origin(c, QQ, whole_year=whole_year)


def test_purchase_crossing_the_last_second_of_a_season(world):
    from test_r2c_cutover import exchange_at_boundary
    from test_r2c_practice import Practice
    c = Practice()
    c.w = world('wahlap', self_selected=True)
    exchange_at_boundary(c)


def test_a_retracted_milestone_stays_out_of_shared_archives(cases):
    from test_makina_r2c_audit import QQ, bind
    from test_r2c_cutover import revoked_moment
    revoked_moment(cases, QQ, bind)


def test_recovery_after_old_or_incomplete_progress(world):
    from test_r2c_cutover import recovered_pointer
    from test_r2c_practice import Practice
    c = Practice()
    c.w = world('wahlap', self_selected=True)
    recovered_pointer(c)
