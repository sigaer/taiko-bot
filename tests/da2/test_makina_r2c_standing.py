"""A correction can change one standing without changing the actual play or its date."""
import pytest

from test_growth_postgres import db, world  # noqa: F401
from test_makina_r2c_equivalence import cases  # noqa: F401


@pytest.mark.usefixtures('score_contracts', 'empty_score_database')
@pytest.mark.parametrize('source', ['wahlap', 'hiroba'])
@pytest.mark.parametrize(('mode', 'before', 'tail'), [
    ('ordinary', False, True), ('pb', False, True), ('pb', True, False),
    ('crown', False, False), ('crown', True, True)])
def test_corrected_standing(cases, source, mode, before, tail):
    from test_r2c_standing import corrected
    corrected(cases, source, mode, before, True, tail)
