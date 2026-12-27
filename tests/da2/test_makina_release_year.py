"""Run the same annual corrections through disposable PostgreSQL, SLIM and growth RLS."""
import pytest
from test_growth_postgres import db, world  # noqa: F401
from test_makina_r2c_equivalence import cases  # noqa: F401

pytestmark = pytest.mark.usefixtures('score_contracts', 'empty_score_database')


def test_verified_year_unknown_month(cases):
    from test_release_year_evidence import across_new_year
    across_new_year(cases)


def test_late_play_revises_the_same_letter(cases):
    from test_release_year_evidence import backfill
    backfill(cases)
