"""Shared structural admission floors and direction-comparison references."""
from types import MappingProxyType

SPEED_STIMULUS = MappingProxyType(dict(seconds=8, coverage=.12, longest=4, bars=3))
SPEED_TRAINING = MappingProxyType(dict(SPEED_STIMULUS, coverage=.15, longest=5))
STAMINA = MappingProxyType(dict(seconds=10, coverage=.20, longest=7))
COMPLEX = MappingProxyType(dict(seconds=5, coverage=.10, notes=12))
RHYTHM = MappingProxyType(dict(seconds=4, coverage=.055, transitions=4, run=9))
BURST = MappingProxyType(dict(groups=4, bars=3))
PRECISION = MappingProxyType(dict(seconds=20, bars=4, stable=.55, repeat=.65,
                                 pattern=.12, quarter=.40, tail=.50))
