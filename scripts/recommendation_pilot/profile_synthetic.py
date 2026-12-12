"""Deterministic, serial check of calibration and rhythm probes without a player store."""
from contextlib import nullcontext
import json
import random
from time import perf_counter

from taiko_bot.portfolio import score_inputs
from taiko_bot.recommendation_pilot.intelligence_r19 import GENERAL_FEATURES, allowed_family, context_for
from taiko_bot.recommendation_pilot.personal_rhythm_r19 import RHYTHM_FEATURES, RhythmProfile
from taiko_bot.recommendation_pilot.residual_r19 import ResidualCalibration
from .benchmark_calibration import digest
from .stage_profile import instrument


def fixture():
    rng = random.Random(123)
    rows, rhythm = [], {}
    for i in range(1368):
        cid = str(i)
        features = {k: rng.random() for k in GENERAL_FEATURES}
        rows.append(dict(canonicalChartId=cid, familyId=str(i % 1150), features=features,
                         valid=True, predictedPB=920000, scoreCeiling=1000000, residual=10000))
        rhythm[cid] = dict(eligibleForProfile=True, features={k: rng.random() for k in RHYTHM_FEATURES},
                           groups=['ordinary_16'])
    contexts = sorted({context_for(r['familyId']) for r in rows})
    train = {}
    for context in contexts:
        for model in range(2):
            train[context, model] = [
                dict(r, normalizedResidual=(.02 if model else r['features']['density'] * .05)
                     + rng.random() * .001)
                for r in rows if allowed_family(r['familyId'], context)]

    def compute(context):
        chosen = [r for r in rows if context_for(r['familyId']) == context]
        results = {r['canonicalChartId']: [] for r in chosen}
        for model in range(2):
            cal = ResidualCalibration(train[context, model])
            profile = RhythmProfile(cal, rhythm)
            for row in chosen:
                results[row['canonicalChartId']].append((cal.apply(row), profile.match(row)))
        return results

    return contexts, compute


def main():
    contexts, compute = fixture()
    reference = None
    for timed in (False, True, True, False, False, True):
        with (instrument() if timed else nullcontext()) as report:
            start = perf_counter()
            results = score_inputs.score_splits(contexts, compute)
            elapsed = perf_counter() - start
        checksum = digest(results)
        del results
        if reference is None:
            reference = checksum
        elif checksum != reference:
            raise AssertionError('synthetic calibration results differ')
        print(json.dumps(dict(seconds=elapsed, sha256=checksum, stages=report)), flush=True)


if __name__ == '__main__':
    main()
