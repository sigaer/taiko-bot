"""An owned immutable mapping whose already-frozen branches can be shared."""
from collections.abc import Mapping
from types import MappingProxyType


class FrozenMapping(Mapping):
    __slots__ = ('__data',)

    def __init__(self, items, *, _memo=None):
        # Own the dictionary: a caller's MappingProxyType can still wrap mutable data.
        values = items if type(items) is dict else dict(items)
        memo = {} if _memo is None else _memo
        object.__setattr__(self, '_FrozenMapping__data', MappingProxyType(
            {key: freeze(value, memo) for key, value in values.items()}))

    def __setattr__(self, name, value):
        raise TypeError('frozen mapping')

    def __getitem__(self, key):
        return self.__data[key]

    def __iter__(self):
        return iter(self.__data)

    def __len__(self):
        return len(self.__data)

    def __contains__(self, key):
        return key in self.__data

    def get(self, key, default=None):
        return self.__data.get(key, default)

    def items(self):
        return self.__data.items()

    def keys(self):
        return self.__data.keys()

    def values(self):
        return self.__data.values()

    def copy(self):
        return self.__data.copy()

    def __repr__(self):
        return repr(self.__data)

    def __str__(self):
        return str(self.__data)


def freeze(value, _memo=None):
    """Share completed subtrees only within one freeze of an acyclic input."""
    kind = type(value)
    if value is None or kind in (str, int, float, bool, FrozenMapping):
        return value
    # Each neighbor contributes up to four (feature, difference) pairs.
    if kind is tuple and len(value) == 2 and type(value[0]) is str and type(value[1]) is float:
        return value
    memo = {} if _memo is None else _memo
    key = id(value)
    cached = memo.get(key)
    if cached is not None:
        return cached[1]
    if kind is dict:
        frozen = FrozenMapping(value, _memo=memo)
    elif isinstance(value, (list, tuple)):
        frozen = tuple(freeze(item, memo) for item in value)
    elif isinstance(value, Mapping) and not isinstance(value, FrozenMapping):
        frozen = FrozenMapping(value, _memo=memo)
    else:
        return value
    # Keep the input alive as well. Custom mappings can yield transient objects.
    memo[key] = (value, frozen)
    return frozen
