import pytest
from da2.ourtaiko import encode


def test_api_input_order_is_not_a_new_revision():
    rows = [{'id': 'a', 'name': '甲'}, {'id': 'b'}]
    assert encode(rows) == encode(rows[::-1])
    for bad in [[], [{}], [rows[0], rows[0]], [{'id': ''}]]:
        with pytest.raises(ValueError):
            encode(bad)
