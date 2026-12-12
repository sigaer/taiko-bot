"""Synthetic calibration and rhythm timing. Run with PYTHONPATH pointing at the checkout under test.

Baseline 04f427bf46ff99c447a31d3f14fb79eaedd657e8, CPython 3.11.18 / NumPy 2.4.6.
Compare printed digests before timings. Excludes prediction, final scoring and delivery.
"""
import hashlib
import json
import random
import time

from taiko_bot.recommendation_pilot.intelligence_r19 import GENERAL_FEATURES, allowed_family, context_for
from taiko_bot.recommendation_pilot.personal_rhythm_r19 import RHYTHM_FEATURES, RhythmProfile
from taiko_bot.recommendation_pilot.residual_r19 import ResidualCalibration


def digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def main():
    rng = random.Random(123)
    rows, rhythm = [], {}
    for i in range(1368):
        cid = str(i)
        features = {k: rng.random() for k in GENERAL_FEATURES}
        rows.append(dict(canonicalChartId=cid, familyId=str(i % 1150), features=features,
                         valid=True, predictedPB=920000, scoreCeiling=1000000, residual=10000))
        rhythm[cid] = dict(eligibleForProfile=True, features={k: rng.random() for k in RHYTHM_FEATURES},
                           groups=['ordinary_16'])

    hashes = []
    elapsed = 0
    for context in sorted({context_for(r['familyId']) for r in rows}):
        chosen = [r for r in rows if context_for(r['familyId']) == context]
        for model in range(2):
            # Exercise local and nearly constant residual patterns on the same charts.
            train = [dict(r, normalizedResidual=(.02 if model else r['features']['density'] * .05)
                          + rng.random() * .001) for r in rows if allowed_family(r['familyId'], context)]
            start = time.perf_counter()
            cal = ResidualCalibration(train)
            profile = RhythmProfile(cal, rhythm)
            results = [(cal.apply(r), profile.match(r)) for r in chosen]
            elapsed += time.perf_counter() - start
            hashes.append(digest([cal.describe(), profile.profile(), profile.train, profile.audit, results]))
    print(f'{elapsed:.3f}s', hashlib.sha256(str(hashes).encode()).hexdigest())


if __name__ == '__main__':
    main()
