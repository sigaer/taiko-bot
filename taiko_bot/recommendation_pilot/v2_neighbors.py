"""Exact max-IQR neighbors for a single course and training split."""
import numpy as np


def _safe(vector):
    # Keep larger integers on Python's exact subtraction path.
    return all(type(v) is float or (type(v) is int and abs(v) <= 2**52) for v in vector)


class V2Neighbors:
    def __init__(self, pool, scales):
        self.pool = pool
        self.rows = sorted(pool.values(), key=lambda r: r['chart'])
        self.vectors = None
        if _safe(scales) and all(_safe(row['vector']) for row in self.rows):
            self.vectors = np.array([row['vector'] for row in self.rows], dtype=np.float64)
            self.scales = np.array(scales, dtype=np.float64)

    def nearest(self, vector):
        if self.vectors is None or not _safe(vector):
            return None
        with np.errstate(all='ignore'):
            delta = np.abs(self.vectors - vector)
            # Zero IQR permits exact matches only, including signed zero.
            ratios = np.where(self.scales > 0, delta / self.scales,
                              np.where(delta == 0, 0.0, np.inf))
            distances = ratios.max(axis=1)
        # Stable distance sort retains the chart-id tie break from construction.
        eligible = np.flatnonzero(distances <= 1)
        chosen = eligible[np.argsort(distances[eligible], kind='stable')[:24]]
        return [(float(distances[i]), self.rows[i]) for i in chosen]
