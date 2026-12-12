"""Three-way pinned replay and an optional, untimed audit of every chart's evidence."""
from hashlib import sha256
import gc
import itertools
import json
from time import perf_counter_ns
from unittest.mock import patch


def schedule(rounds, samples, three_way):
    if three_way:
        if samples != 2:
            raise ValueError('three-way comparison requires small and large samples')
        arms = ('M0', 'P3-1', 'candidate')
        yield 0, 0, arms
        for index, order in enumerate(itertools.islice(itertools.permutations(arms), rounds)):
            yield index, 1, order
        # Revisit the small sample after large requests in the same workers.
        yield 1, 0, arms[::-1]
    else:
        for index in range(rounds):
            for case in (range(samples) if index % 2 == 0 else reversed(range(samples))):
                yield index, case, ('M0', 'candidate') if index % 2 == 0 else ('candidate', 'M0')


def audit(execute, request):
    from taiko_bot.portfolio import contracts, r3_quality, score_inputs

    original = r3_quality.score_charts
    checksum = sha256()
    totals = dict(mode='audit', charts=0, sharedRhythm=0)
    before = gc.isenabled(), gc.get_threshold(), gc.get_freeze_count()

    decisions = score_inputs._decisions
    gc_start = 0

    def collect(phase, info):
        nonlocal gc_start
        if phase == 'start':
            gc_start = perf_counter_ns()
        else:
            totals['tailGcNs'] += perf_counter_ns() - gc_start
            totals['tailCollections'][info['generation']] += 1

    def start_tail(*args, **kwargs):
        nonlocal start
        result = decisions(*args, **kwargs)
        start = perf_counter_ns()
        totals.update(tailGcNs=0, tailCollections=[0, 0, 0])
        gc.callbacks.append(collect)
        return result

    def score(*args, **kwargs):
        try:
            snapshot = original(*args, **kwargs)
        finally:
            if collect in gc.callbacks:
                gc.callbacks.remove(collect)
                totals['tailNs'] = perf_counter_ns() - start

        for chart in snapshot.charts:
            evidence = chart.evidence
            if 'decision' in evidence:
                totals['charts'] += 1
                if 'personal_rhythm' in evidence and evidence['personal_rhythm'] is evidence['decision'].get('personalRhythm'):
                    totals['sharedRhythm'] += 1
            # Preserve key order and scalar types. Only the aggregate digest leaves the worker.
            checksum.update(json.dumps(contracts.plain(evidence), allow_nan=False).encode() + b'\n')
        return snapshot

    with patch.object(r3_quality, 'score_charts', score), patch.object(score_inputs, '_decisions', start_tail):
        result = execute(request)
    if not totals['charts'] or before != (gc.isenabled(), gc.get_threshold(), gc.get_freeze_count()):
        raise AssertionError('no scored charts or GC state changed')
    totals['evidenceSHA256'] = checksum.hexdigest()
    start = perf_counter_ns()
    totals['collectedAfter'] = gc.collect()
    totals['collectAfterNs'] = perf_counter_ns() - start
    return dict(profile=totals, original=result)


def install():
    from taiko_bot.portfolio import worker
    execute = worker.execute
    worker.execute = lambda request: audit(execute, request)
    worker.main()
