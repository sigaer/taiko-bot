import json
from da2.groupmate import day, encode, decode


def test_group_state_types_and_boundary():
    for name, obj in [('group_switch',{2:False}),('record_taiko1',{3:8}),('list_protect',{1:{2,3}})]:
        assert decode(name,json.loads(encode(name,obj))) == obj
    assert day('record_taiko2',57599) != day('record_taiko2',57600)
    assert day('list_protect',57599) == day('list_protect',57600)
