"""SLIM, growth RLS and archived chapter corrections in a disposable database."""
import pytest
from test_growth_postgres import db, world  # noqa: F401
from test_makina_r2c_equivalence import cases  # noqa: F401

pytestmark = pytest.mark.usefixtures("score_contracts", "empty_score_database")


def test_a_real_pb_with_the_same_play_clock_and_a_new_baseline(cases):
    from test_r2c_chapter_review import same_clock
    same_clock(cases)


@pytest.mark.parametrize('confirm', [False, True])
def test_late_corrections_before_weekly_preview_and_confirmation(cases, confirm):
    from test_r2c_chapter_review import weekly_share
    weekly_share(cases, confirm=confirm)


def test_monthly_comparison_and_opening_use_current_evidence(cases):
    from test_r2c_chapter_review import monthly_comparison
    monthly_comparison(cases)
