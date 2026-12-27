"""SLIM, account checks, first-week settlement and correspondence against the installed PG contract."""
import pytest
from test_growth_postgres import db, world  # noqa: F401


pytestmark = pytest.mark.usefixtures('score_contracts', 'empty_score_database')


@pytest.mark.parametrize('source,path', [('wahlap', 'cross_year'), ('wahlap', 'late'), ('hiroba', 'hiroba')])
def test_calendar_and_ledger(world, source, path):
    import test_release_calendar
    from test_r2c_practice import Practice
    c = Practice()
    c.w = world(source, self_selected=True)
    getattr(test_release_calendar, path)(c)
