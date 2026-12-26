"""SLIM, growth RLS and archived chapter corrections in a disposable database."""
import pytest
from test_growth_postgres import db, world  # noqa: F401
from test_makina_r2c_equivalence import cases  # noqa: F401

pytestmark = pytest.mark.usefixtures("score_contracts", "empty_score_database")


def test_a_real_pb_with_the_same_play_clock_and_a_new_baseline(cases):
    from test_r2c_chapter_review import same_clock
    same_clock(cases)
