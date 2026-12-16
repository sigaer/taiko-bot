"""Per-fit history matrix. Core remains responsible for exact distances and ties."""
import numpy as np

from sakura_taiko_core.recommendation import estimator as core


class IndexedHistory(tuple):
    """Owned by one immutable profile, never reused across training splits."""

    def __init__(self, samples):
        self.vectors = np.array([s.vector for s in samples], dtype=np.float64).T.copy()
        self.levels = np.array([s.level for s in samples])
        self.precise = np.array([s.accuracy_rate > 0 and s.accuracy_power > 0 for s in samples])
        self.exact = {}
        self.bands = {}
        self.max_const = max((s.const_value for s in self if s.const_value > 0), default=0.)
        self.positions = {}
        for i, sample in enumerate(samples):
            self.positions.setdefault(sample.identity, []).append(i)

    def exact_pool(self, level):
        if level not in self.exact:
            self.exact[level] = core._select_exact_pool(self, level)
        return self.exact[level]

    def band_cap(self, constant):
        if constant not in self.bands:
            self.bands[constant] = core._difficulty_band_cap(self, constant)
        return self.bands[constant]

    def evidence_pool(self, identity, vector, level):
        # All eight terms are nonnegative. Even at the cutoff keep a wide
        # roundoff band and let Core recompute every contender in source order.
        with np.errstate(over='ignore', invalid='ignore'):
            delta = self.vectors - np.asarray(vector)[:, None]
            delta *= delta
            distances = (delta * _WEIGHTS).sum(axis=0)
        if not np.isfinite(distances).all():
            return [s for s in self if s.identity != identity]
        eligible = np.ones(len(self), dtype=bool)
        if identity in self.positions:
            eligible[self.positions[identity]] = False
        keep = np.zeros(len(self), dtype=bool)

        def include(mask, limit):
            subset = distances[mask]
            if len(subset) <= limit:
                keep[mask] = True
            else:
                cutoff = np.partition(subset, limit - 1)[limit - 1]
                keep[mask] |= subset <= cutoff + max(1., cutoff) * 1.e-12

        include(eligible & self.precise, core.PRECISION_EVIDENCE_LIMIT)
        if level is not None:
            same = self.levels == level
            include(eligible & same, core.SAME_LEVEL_NEIGHBORS)
            include(eligible & ~same, core.TOTAL_NEIGHBORS)
        return [self[i] for i in np.flatnonzero(keep).tolist()]


_WEIGHTS = np.array(getattr(core, 'HISTORY_DISTANCE_WEIGHTS', ()))[:, None]


def indexed(samples):
    if len(samples) < 128 or not len(_WEIGHTS):
        return samples
    return IndexedHistory(samples)
