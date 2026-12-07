"""Request-local exact neighbor preparation; the R1.9 distance and ordering stay unchanged."""
from collections import OrderedDict
from math import sqrt

import numpy as np

from .intelligence_r19 import number


class NeighborIndex:
    CACHE_LIMIT = 256
    NEIGHBORS = 48

    def __init__(self, rows, scale):
        self.scale = tuple(scale.items())
        self.minimum = max(2, len(scale) // 2)
        self.rows = [(row, self._values(row['features'])) for row in rows]
        self.cache = OrderedDict()
        # IEEE double operations are applied in the original feature order;
        # avoid a parallel/pairwise reduction that could change tie distances.
        self.vectorized = len(self.rows) >= 32 and all(
            value is None or type(value) is float or abs(value) <= 2 ** 52
            for _, values in self.rows for value in values)
        if self.vectorized:
            self.columns = np.array([[0.0 if v is None else v for v in values]
                                     for _, values in self.rows], dtype=np.float64).T.copy()
            self.valid = np.array([[v is not None for v in values]
                                   for _, values in self.rows], dtype=bool).T.copy()

    def _values(self, features):
        return tuple(value if number(value := features.get(key)) else None for key, _ in self.scale)

    def nearest(self, target, limit=24):
        values = self._values(target['features'])
        key = target['familyId'], values
        cached = self.cache.get(key)
        if cached is None or limit > self.NEIGHBORS:
            found = self._distances(values, target['familyId'])
            found.sort(key=lambda item: (item[0], item[1]['canonicalChartId']))
            cached, seen = [], set()
            for distance, row, other in found:
                if row['familyId'] not in seen:
                    diffs = [(name, abs(left - right) / width)
                             for (name, width), left, right in zip(self.scale, values, other)
                             if left is not None and right is not None]
                    cached.append((distance, row, sorted(diffs, key=lambda item: -item[1])[:4]))
                    seen.add(row['familyId'])
                if len(cached) >= max(limit, self.NEIGHBORS):
                    break
            if limit <= self.NEIGHBORS:
                self.cache[key] = cached
                self.cache.move_to_end(key)
                if len(self.cache) > self.CACHE_LIMIT:
                    self.cache.popitem(last=False)
        else:
            self.cache.move_to_end(key)
        # Callers may edit their explanation without mutating later predictions.
        return [(distance, row, list(diffs)) for distance, row, diffs in cached[:limit]]

    def _distances(self, values, family):
        if self.vectorized and all(v is None or type(v) is float or abs(v) <= 2 ** 52 for v in values):
            total = np.zeros(len(self.rows), dtype=np.float64)
            count = np.zeros(len(self.rows), dtype=np.int64)
            with np.errstate(over='ignore', under='ignore', invalid='ignore', divide='ignore'):
                for i, ((_, width), left) in enumerate(zip(self.scale, values)):
                    if left is not None:
                        diff = np.abs(left - self.columns[i]) / width
                        total += np.where(self.valid[i], diff * diff, 0.0)
                        count += self.valid[i]
                distances = np.sqrt(total / count).tolist()
            return [(d, row, other) for d, n, (row, other) in zip(distances, count, self.rows)
                    if n >= self.minimum and row['familyId'] != family]
        found = []
        for row, other in self.rows:
            if row['familyId'] == family:
                continue
            diffs = [abs(left - right) / width for (_, width), left, right in zip(self.scale, values, other)
                     if left is not None and right is not None]
            if len(diffs) >= self.minimum:
                found.append((sqrt(sum(v * v for v in diffs) / len(diffs)), row, other))
        return found
