"""Request-local index for necessary conditions of structure_distance <= 1."""
import numpy as np

BANDS = np.array((1, 2.5, 3, .20, .25, 20, .09))[:, None]


def _coordinates(entry):
    timing = entry['timing']
    whole = timing['whole']
    return (entry['stars'], whole['median2sHz'], whole['peak4sHz'], whole['stable'],
            timing['lastQuarter']['stable'], timing['colorChangesPer100'],
            timing['subdivisions']['24'])


class StructureIndex:
    """Apply the shared seven bounds once per target, before axis-specific checks."""

    def __init__(self, structures, observed):
        self.rows = list(observed)
        self.structures = structures
        self.cache = {}
        self.coordinates = None
        if len(self.rows) >= 32:
            try:
                self.coordinates = np.array([_coordinates(structures[k]) for k in self.rows],
                                            dtype=np.float64).T.copy()
                if not np.isfinite(self.coordinates).all():
                    self.coordinates = None
            except (KeyError, TypeError, ValueError):
                # Partial offline fixtures may not carry timing for unrelated charts.
                pass

    def candidates(self, cid):
        if self.coordinates is None:
            return self.rows
        if cid not in self.cache:
            try:
                target = np.asarray(_coordinates(self.structures[cid]), dtype=np.float64)
            except (KeyError, TypeError, ValueError):
                return self.rows
            if not np.isfinite(target).all():
                return self.rows
            delta = self.coordinates - target[:, None]
            np.abs(delta, out=delta)
            delta /= BANDS
            eligible = (delta <= 1).all(axis=0)
            self.cache[cid] = [self.rows[i] for i in np.flatnonzero(eligible).tolist()]
        return self.cache[cid]
