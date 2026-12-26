"""Use the production ledger dialect and actual SLIM scores for anniversary cutoffs."""
import pytest

from test_growth_postgres import db, world  # noqa: F401
from test_makina_r2c_equivalence import cases  # noqa: F401


@pytest.mark.usefixtures('score_contracts', 'empty_score_database')
@pytest.mark.parametrize('source', ['wahlap', 'hiroba'])
def test_ledger_anniversaries(cases, source):
    from test_r2c_anniversary_counts import delayed_album
    delayed_album(cases, source)
