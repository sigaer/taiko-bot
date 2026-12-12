"""Synthetic R3 decisions with stub predictions, real calibration, refinement and freezing."""
import argparse
from contextlib import nullcontext
from datetime import datetime, timezone
import gc
from hashlib import sha256
import json
from pathlib import Path
import random
import sys
from time import perf_counter_ns
from types import SimpleNamespace

from taiko_bot.portfolio import contracts, score_inputs as scoring
from taiko_bot.recommendation_pilot.intelligence_r19 import DIMENSIONS
from taiko_bot.recommendation_pilot.rhythm_features_r19 import RHYTHM_FEATURES
from .evidence_profile import instrument

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tests' / 'recommendation_pilot'))
from test_pb_r173 import row as example


class Session:
    base = SimpleNamespace(samples=())

    def __init__(self, model):
        self.model = model

    def restrict(self, allowed):
        self.pool = sorted(allowed)

    def predict(self, target, *, explain, **kwargs):
        song = target['song_id'] if self.model == 'V1' else int(target.split(':')[1])
        result = example(song, pb=900000 + song % 37 * 1000)['prediction']
        if self.model == 'V1':
            result['sixDimensionDemand'] = {key: (song * (i+1)) % 23 for i, key in enumerate(DIMENSIONS)}
        else:
            result['stableScoreEstimate'] = None
        if explain:
            families = self.pool[:12 if self.model == 'V1' else 24]
            neighbors = [dict(familyId=f, canonicalChartId=f + ':course:4', distance=i/24,
                              personalPB=910000, scoreCeiling=1100000) for i, f in enumerate(families)]
            result.update(neighborEvidence=neighbors, neighborFamilies=families,
                          provenance=dict(songFamilyExcluded=True))
            if self.model == 'V2':
                result['provenance'].update(trainingFamilies=list(self.pool), neighborEvidence=neighbors)
        return result


def fixture(size):
    rng = random.Random(123)
    charts, rows, rhythm, features = [], [], {}, {}
    now = datetime(2026, 11, 30, tzinfo=timezone.utc)
    for song in range(1, size+1):
        family = f'song:{song}'
        cid = family + ':course:4'
        pb = 900000 + song % 37 * 1000
        charts.append(contracts.ChartContext(cid, family, 'test', 4, 8, pb, {'high_score': pb},
                                             {'rhythm': {'sourceHash': 'test'}}))
        rows.append(dict(canonicalChartId=cid, song_id=song, level=4, title='test', star=8,
                         currentPB=pb, familyId=family, cohort={}, scoreCeiling=1100000))
        features[song, 4] = dict(bpm=120+song%70, 平均密度=rng.random(), score=rng.random())
        rhythm[cid] = dict(eligibleForProfile=True, features={k: rng.random() for k in RHYTHM_FEATURES},
                           groups=['ordinary_16'], maxBPM=150)
    snapshot = contracts.PlayerSnapshot('pub', 'fp', 'catalog', now.isoformat(), charts, {})
    sessions = {key: Session(key) for key in ('V1', 'V2')}
    decisions = scoring._decisions(rows, sessions, {}, now, now, features, rhythm, set())
    return snapshot, decisions


def attach(snapshot, decisions):
    return scoring.replace(snapshot, charts=[
        scoring.replace(c, evidence={**contracts.plain(c.evidence), **decisions[c.chart_id]})
        if c.chart_id in decisions else c for c in snapshot.charts])


def run(size, rounds):
    snapshot, decisions = fixture(size)
    reference = None
    modes = [mode for i in range(rounds) for mode in (('time', None) if i % 2 else (None, 'time'))]
    for mode in [*modes, 'count']:
        gc.collect()
        with instrument(mode) if mode else nullcontext() as probe:
            if probe:
                probe.begin()
            start = perf_counter_ns()
            result = attach(snapshot, decisions)
            elapsed = perf_counter_ns() - start
        digest = sha256()
        for chart in result.charts:
            digest.update(json.dumps(contracts.plain(chart), allow_nan=False).encode())
        del result
        if reference is not None and digest.hexdigest() != reference:
            raise AssertionError('instrumentation changed the frozen output')
        reference = digest.hexdigest()
        print(json.dumps(dict(charts=size, mode=mode or 'plain', sha256=reference,
                              elapsedNs=None if mode == 'count' else elapsed,
                              profile=probe.report() if probe else None)), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--charts', type=int, choices=(64, 270, 1368), default=1368)
    parser.add_argument('--rounds', type=int, choices=(1, 2, 3), default=3)
    options = parser.parse_args()
    run(options.charts, options.rounds)
