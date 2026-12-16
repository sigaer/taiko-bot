"""An owned immutable mapping whose already-frozen branches can be shared."""
from collections.abc import Mapping
from types import MappingProxyType


class FrozenMapping(Mapping):
    __slots__ = ('__data',)

    def __init__(self, items):
        # Own the dictionary: a caller's MappingProxyType can still wrap mutable data.
        values = items if type(items) is dict else dict(items)
        object.__setattr__(self, '_FrozenMapping__data', MappingProxyType(
            {key: freeze(value) for key, value in values.items()}))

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


def freeze(value):
    if value is None or type(value) in (str, int, float, bool):
        return value
    if type(value) is dict:
        return FrozenMapping(value)
    if isinstance(value, FrozenMapping):
        return value
    if isinstance(value, Mapping):
        return FrozenMapping(value)
    if isinstance(value, (list, tuple)):
        return tuple(freeze(v) for v in value)
    return value
