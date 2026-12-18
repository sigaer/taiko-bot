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
        self.pending = {}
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
            self.complete = self.valid.all()
            self.counts = self.valid.sum(axis=0)

    def _prepare_order(self):
        """Integer keys that reproduce the original sort and family deduplication in numpy.

        by_id is the stable ordering by canonicalChartId, so equal ids keep
        row order exactly as the original stable list sort does. Equal family ids (by
        hash and ==, as the original seen-set compares them) share one code.
        """
        ids = [row['canonicalChartId'] for row, _ in self.rows]
        try:
            by_id = sorted(range(len(ids)), key=ids.__getitem__)
        except TypeError:  # ids that do not compare: keep the original sort, which decides per pair
            return False
        self.by_id = np.asarray(by_id, dtype=np.intp)
        self.family_codes = {}
        self.family = np.array([self.family_codes.setdefault(row['familyId'], len(self.family_codes))
                                for row, _ in self.rows], dtype=np.int64)
        return True

    def _values(self, features):
        return tuple(value if number(value := features.get(key)) else None for key, _ in self.scale)

    def nearest(self, target, limit=24):
        values = self._values(target['features'])
        key = target['familyId'], values
        cached = self.cache.get(key)
        if cached is None or limit > self.NEIGHBORS:
            want = max(limit, self.NEIGHBORS)
            cached = self._chosen(values, target['familyId'], want)
            if cached is None:
                cached = [(distance, row, self._explain(values, other))
                          for distance, row, other in self._chosen_by_list(values, target['familyId'], want)]
            if limit <= self.NEIGHBORS:
                self.cache[key] = cached
                self.cache.move_to_end(key)
                if len(self.cache) > self.CACHE_LIMIT:
                    self.cache.popitem(last=False)
        else:
            self.cache.move_to_end(key)
        # Callers may edit their explanation without mutating later predictions.
        return [(distance, row, list(diffs)) for distance, row, diffs in cached[:limit]]

    def _explain(self, values, other):
        diffs = [(name, abs(left - right) / width)
                 for (name, width), left, right in zip(self.scale, values, other)
                 if left is not None and right is not None]
        return sorted(diffs, key=lambda item: -item[1])[:4]

    def prime(self, targets, limit):
        """Batch independent calibration lookups, preserving feature addition order."""
        if not self.vectorized or not self.ordered or len(targets) < 16 or not self.scale:
            return
        for offset in range(0, len(targets), 32):
            chunk = targets[offset:offset + 32]
            keys = [(r['familyId'], self._values(r['features'])) for r in chunk]
            if any(type(x) is int and abs(x) > 2**52 for _, v in keys for x in v):
                continue
            left = np.array([v for _, v in keys], dtype=np.float64).T
            total = np.zeros((len(chunk), len(self.rows)))
            count = np.zeros_like(total, dtype=np.int32)
            with np.errstate(all='ignore'):
                for i, width in enumerate(self.widths):
                    valid = ~np.isnan(left[i, :, None]) & self.valid[i]
                    diff = (left[i, :, None] - self.columns[i]) / width
                    diff[~valid] = 0.
                    total += diff * diff
                    count += valid
                distances = np.sqrt(total / count)
            codes = np.array([self.family_codes.get(f, -1) for f, _ in keys])
            eligible = (count >= self.minimum) & (self.family != codes[:, None])
            if not np.isfinite(distances[eligible]).all():
                continue
            distances[~eligible] = np.inf
            order = self.by_id[np.argsort(distances[:, self.by_id], axis=1, kind='stable')]
            for key, row, ranked, n in zip(keys, distances, order, eligible.sum(axis=1)):
                chosen = ranked[:min(n, limit)] if len(self.family_codes) == len(self.rows) else self._distinct(ranked[:n], limit)
                self.pending[key] = (limit, [(d, self.rows[i][0]) for d, i in
                                             zip(row[chosen].tolist(), chosen.tolist())])

    def nearest_rows(self, target, limit):
        """Distance and row only for calibration, without building unused explanations."""
        values = self._values(target['features'])
        family = target['familyId']
        prepared = self.pending.pop((family, values), None)
        if prepared and prepared[0] >= limit:
            return prepared[1][:limit]
        chosen = self._chosen(values, family, limit, explain=False)
        if chosen is None:
            return [(d, row) for d, row, _ in self._chosen_by_list(values, family, limit)]
        return chosen

    def _chosen(self, values, family, want, *, explain=True):
        """The first want rows, one per family, in (distance, canonicalChartId) order; None to use the list path."""
        vector = self._vector(values)
        if vector is None or not self.ordered:
            return None
        distances, count = vector
        eligible = count >= self.minimum
        code = self.family_codes.get(family)
        if code is not None:
            eligible &= self.family != code
        rows = self.by_id[eligible[self.by_id]]
        if not len(rows):
            return []
        near = distances[rows]
        if np.isnan(near).any():  # NaN has no place in the original comparison sort; let it decide
            return None
        rows = rows[np.argsort(near, kind="stable")]
        if len(self.family_codes) == len(self.rows):
            chosen = rows[:want]
        else:
            # Python dict preserves the first occurrence. Stop as soon as all
            # requested distinct families are known, even for very large fits.
            chosen = self._distinct(rows, want)
        if not explain:
            return [(d, self.rows[i][0]) for d, i in zip(distances[chosen].tolist(), chosen.tolist())]
        return [(distance, self.rows[i][0], diffs) for distance, i, diffs
                in zip(distances[chosen].tolist(), chosen.tolist(), self._explain_many(values, chosen))]

    def _distinct(self, rows, want):
        first = {}
        for i in rows.tolist():
            first.setdefault(self.rows[i][0]['familyId'], i)
            if len(first) == want:
                break
        return np.fromiter(first.values(), dtype=np.intp)[:want]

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
        found.sort(key=lambda item: (item[0], item[1]['canonicalChartId']))
        chosen, seen = [], set()
        for item in found:
            if item[1]['familyId'] not in seen:
                chosen.append(item)
                seen.add(item[1]['familyId'])
            if len(chosen) >= want:
                break
        return chosen

    def _vector(self, values):
        if not (self.vectorized and all(v is None or type(v) is float or abs(v) <= 2 ** 52 for v in values)):
            return None
        used = [i for i, left in enumerate(values) if left is not None]
        if not used:
            return np.full(len(self.rows), np.nan), np.zeros(len(self.rows), dtype=np.int64)
        left = np.array([values[i] for i in used], dtype=np.float64)
        all_features = len(used) == len(values)
        valid = self.valid if all_features else self.valid[used]
        columns = self.columns if all_features else self.columns[used]
        widths = self.widths if all_features else self.widths[used]
        with np.errstate(over='ignore', under='ignore', invalid='ignore', divide='ignore'):
            diff = left[:, None] - columns
            np.abs(diff, out=diff)
            diff /= widths[:, None]
            diff *= diff
            if not self.complete:
                diff[~valid] = 0.0
            # Ordered accumulation preserves ties without a second full matrix.
            total = np.cumsum(diff, axis=0, out=diff)[-1]
            count = self.counts if all_features else valid.sum(axis=0)
            return np.sqrt(total / count), count

    def _distances(self, values, family):
        vector = self._vector(values)
        if vector is not None:
            distances, count = vector
            return [(d, row, other) for d, n, (row, other) in zip(distances.tolist(), count, self.rows)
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
