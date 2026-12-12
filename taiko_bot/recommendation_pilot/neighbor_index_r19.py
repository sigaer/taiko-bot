"""Request-local exact neighbor preparation; the R1.9 distance and ordering stay unchanged."""
from collections import OrderedDict
from dataclasses import dataclass, field
from math import sqrt

import numpy as np

from .intelligence_r19 import number


@dataclass(slots=True)
class _Neighborhood:
    # Keep the full ranked window so a larger limit or radius can reuse it.
    # Equal int/float keys can round differently on the scalar path.
    values: tuple
    ranked: list[tuple[float, int]]
    vectorized: bool
    explanations: dict[int, list] = field(default_factory=dict)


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
            self.names = [name for name, _ in self.scale]
            self.widths = np.array([width for _, width in self.scale], dtype=np.float64)
            self.ordered = self._prepare_order()

    def _prepare_order(self):
        """Integer keys that reproduce the original sort and family deduplication in numpy.

        rank is each row's place in a stable sort by canonicalChartId, so equal ids keep
        row order exactly as the original stable list sort does. Equal family ids (by
        hash and ==, as the original seen-set compares them) share one code.
        """
        ids = [row['canonicalChartId'] for row, _ in self.rows]
        try:
            by_id = sorted(range(len(ids)), key=ids.__getitem__)
        except TypeError:  # ids that do not compare: keep the original sort, which decides per pair
            return False
        self.rank = np.empty(len(ids), dtype=np.int64)
        self.rank[by_id] = np.arange(len(ids), dtype=np.int64)
        self.family_codes = {}
        self.family = np.array([self.family_codes.setdefault(row['familyId'], len(self.family_codes))
                                for row, _ in self.rows], dtype=np.int64)
        return True

    def _values(self, features):
        return tuple(value if number(value := features.get(key)) else None for key, _ in self.scale)

    def nearest(self, target, limit=24, *, radius=None):
        values = self._values(target['features'])
        key = target['familyId'], values
        cached = self.cache.get(key)
        if cached is None or limit > self.NEIGHBORS:
            want = max(limit, self.NEIGHBORS)
            ranked, vectorized = self._chosen(values, target['familyId'], want)
            cached = _Neighborhood(values, ranked, vectorized)
            if limit <= self.NEIGHBORS:
                self.cache[key] = cached
                self.cache.move_to_end(key)
                if len(self.cache) > self.CACHE_LIMIT:
                    self.cache.popitem(last=False)
        else:
            self.cache.move_to_end(key)
        selected = cached.ranked[:limit]
        if radius is not None:
            selected = [(d, i) for d, i in selected if d <= radius]
        explanations = cached.explanations
        missing = [i for _, i in selected if i not in explanations]
        if missing:
            if cached.vectorized:
                explanations.update(zip(missing, self._explain_many(cached.values, missing)))
            else:
                for i in missing:
                    explanations[i] = self._explain(cached.values, self.rows[i][1])
        # Callers may edit their explanation without mutating later predictions.
        return [(distance, self.rows[i][0], list(explanations[i])) for distance, i in selected]

    def _explain(self, values, other):
        diffs = [(name, abs(left - right) / width)
                 for (name, width), left, right in zip(self.scale, values, other)
                 if left is not None and right is not None]
        return sorted(diffs, key=lambda item: -item[1])[:4]

    def nearest_rows(self, target, limit):
        """Distance and row only for calibration, without building unused explanations."""
        values = self._values(target['features'])
        family = target['familyId']
        ranked, _ = self._chosen(values, family, limit)
        return [(d, self.rows[i][0]) for d, i in ranked]

    def _chosen(self, values, family, want):
        """Return ranked (distance, row index) pairs and whether vector explanations are safe."""
        vector = self._vector(values)
        if vector is None or not self.ordered:
            return self._chosen_by_list(values, family, want)
        distances, count = vector
        eligible = count >= self.minimum
        code = self.family_codes.get(family)
        if code is not None:
            eligible &= self.family != code
        rows = np.flatnonzero(eligible)
        if not len(rows):
            return [], True
        near = distances[rows]
        if np.isnan(near).any():  # NaN has no place in the original comparison sort; let it decide
            return self._chosen_by_list(values, family, want)
        rows = rows[np.lexsort((self.rank[rows], near))]
        _, first = np.unique(self.family[rows], return_index=True)
        first.sort()
        chosen = rows[first[:want]]
        return list(zip(distances[chosen].tolist(), chosen.tolist())), True

    def _explain_many(self, values, chosen):
        """_explain for every chosen row at once, with the same values and the same stable order.

        Within the vectorized range (integers up to 2**52) each difference and quotient
        is exact or rounded once, exactly as in Python. Features a row lacks sort last.
        """
        present = np.array([left is not None for left in values])
        left = np.array([0.0 if v is None else v for v in values], dtype=np.float64)
        usable = self.valid[:, chosen] & present[:, None]
        with np.errstate(over='ignore', under='ignore', invalid='ignore', divide='ignore'):
            diffs = np.abs(left[:, None] - self.columns[:, chosen]) / self.widths[:, None]
        order = np.argsort(np.where(usable, -diffs, np.inf), axis=0, kind='stable')[:4]
        kept = np.minimum(usable.sum(axis=0), 4).tolist()
        top = np.take_along_axis(diffs, order, axis=0).T.tolist()
        return [[(self.names[f], value) for f, value in zip(features[:n], scores[:n])]
                for features, scores, n in zip(order.T.tolist(), top, kept)]

    def _chosen_by_list(self, values, family, want):
        found = self._distances(values, family)
        found.sort(key=lambda item: (item[0], self.rows[item[1]][0]['canonicalChartId']))
        chosen, seen = [], set()
        for distance, i in found:
            row_family = self.rows[i][0]['familyId']
            if row_family not in seen:
                chosen.append((distance, i))
                seen.add(row_family)
            if len(chosen) >= want:
                break
        return chosen, False

    def _vector(self, values):
        if not (self.vectorized and all(v is None or type(v) is float or abs(v) <= 2 ** 52 for v in values)):
            return None
        used = [i for i, left in enumerate(values) if left is not None]
        if not used:
            return np.full(len(self.rows), np.nan), np.zeros(len(self.rows), dtype=np.int64)
        left = np.array([values[i] for i in used], dtype=np.float64)
        valid = self.valid[used]
        with np.errstate(over='ignore', under='ignore', invalid='ignore', divide='ignore'):
            diff = np.abs(left[:, None] - self.columns[used]) / self.widths[used][:, None]
            # cumsum adds one feature at a time in feature order, exactly like the original
            # per-feature loop; a sum() reduction could pair terms and move tie distances.
            total = np.cumsum(np.where(valid, diff * diff, 0.0), axis=0)[-1]
            count = valid.sum(axis=0)
            return np.sqrt(total / count), count

    def _distances(self, values, family):
        vector = self._vector(values)
        if vector is not None:
            distances, count = vector
            return [(d, i) for i, (d, n) in enumerate(zip(distances.tolist(), count))
                    if n >= self.minimum and self.rows[i][0]['familyId'] != family]
        found = []
        for i, (row, other) in enumerate(self.rows):
            if row['familyId'] == family:
                continue
            diffs = [abs(left - right) / width for (_, width), left, right in zip(self.scale, values, other)
                     if left is not None and right is not None]
            if len(diffs) >= self.minimum:
                found.append((sqrt(sum(v * v for v in diffs) / len(diffs)), i))
        return found
