"""Opt-in instrumentation for the isolated QA interpreter. Never imported by the Bot."""
from contextlib import ExitStack, contextmanager
from functools import wraps
import json
import os
import pickle
from time import perf_counter_ns, process_time_ns
from unittest.mock import patch


class Profile:
    def __init__(self):
        self.start = perf_counter_ns()
        self.spans = {}
        self.stack = []
        self.splits = []
        self.transfers = []
        self.fallback = False

    @contextmanager
    def span(self, name):
        # Child spans are inclusive. Subtract only immediate children for self time.
        self.stack.append(0)
        start = perf_counter_ns()
        try:
            yield
        finally:
            elapsed = perf_counter_ns() - start
            nested = self.stack.pop()
            if self.stack:
                self.stack[-1] += elapsed
            item = self.spans.setdefault(name, dict(calls=0, wallNs=0, selfNs=0))
            item['calls'] += 1
            item['wallNs'] += elapsed
            item['selfNs'] += elapsed - nested

    def timed(self, fn, name, *, count_rows=False):
        @wraps(fn)
        def run(*args, **kwargs):
            with self.span(name):
                result = fn(*args, **kwargs)
            if count_rows:
                item = self.spans[name]
                item['rows'] = item.get('rows', 0) + len(result)
            return result
        return run

    def transfer(self, fn, output, *args, **kwargs):
        name = fn.__name__
        offset = output.tell()
        with self.span('pickle.' + name):
            result = fn(*args, **kwargs)
        self.transfers.append(dict(operation=name, size=output.tell() - offset))
        return result

    def record(self):
        return dict(spans=self.spans, splits=self.splits, transfers=self.transfers)


@contextmanager
def instrument():
    from taiko_bot.portfolio import r3_generator, r3_quality, r3_special, score_inputs as scoring
    from taiko_bot.portfolio import score_parallel as parallel
    from taiko_bot.recommendation_pilot.neighbor_index_r19 import NeighborIndex
    from taiko_bot.recommendation_pilot.v2_neighbors import V2Neighbors

    profile = Profile()
    original_split = scoring.score_splits
    original_parallel = parallel._parallel
    original_write = parallel._write_splits
    children = []
    # One small numeric record per child. No scores, ids, paths or pipe protocol changes.
    with ExitStack() as hooks:
        fd = os.memfd_create('qa-stage-counters')
        hooks.callback(os.close, fd)

        def write(compute, contexts, output):
            # Forked copy: drop inherited parent timers, keep the common origin.
            profile.spans.clear()
            profile.stack.clear()
            profile.splits.clear()
            profile.transfers.clear()
            start, cpu = perf_counter_ns(), process_time_ns()
            original_write(compute, contexts, output)
            record = dict(profile.record(), startNs=start-profile.start,
                          endNs=perf_counter_ns()-profile.start, cpuNs=process_time_ns()-cpu)
            payload = json.dumps(record).encode() + b'\n'
            if os.write(fd, payload) != len(payload):
                raise OSError('short profile write')

        def fork(*args, **kwargs):
            try:
                return original_parallel(*args, **kwargs)
            except Exception:
                profile.fallback = True
                raise

        def split(contexts, compute, **kwargs):
            def run(context):
                start, cpu = perf_counter_ns(), process_time_ns()
                with profile.span('context'):
                    result = compute(context)
                profile.splits.append(dict(index=contexts.index(context), charts=len(result),
                    wallNs=perf_counter_ns()-start, cpuNs=process_time_ns()-cpu))
                return result
            with profile.span('scoreSplits'):
                result = original_split(contexts, run, **kwargs)
            return result

        class Transfers:
            @staticmethod
            def dump(value, output, **kwargs):
                return profile.transfer(pickle.dump, output, value, output, **kwargs)

            @staticmethod
            def load(output):
                return profile.transfer(pickle.load, output, output)

            HIGHEST_PROTOCOL = pickle.HIGHEST_PROTOCOL
            PickleError = pickle.PickleError

        hooks.enter_context(patch.object(parallel, 'pickle', Transfers))
        hooks.enter_context(patch.object(parallel, '_write_splits', write))
        hooks.enter_context(patch.object(parallel, '_parallel', fork))
        hooks.enter_context(patch.object(scoring, 'score_splits', split))
        for owner, names in (
            (r3_generator, ('prepare', 'load_material', 'compose')),
            (r3_quality, ('generate', 'score_charts')),
            (r3_special, ('prepare', 'generate')),
            (scoring, ('_observations', 'replace', 'select_targets', 'refine', '_decisions')),
            (scoring.GroupedCoreSession, ('predict',)),
            (scoring.GroupedV2Session, ('predict',)),
            (scoring.ResidualCalibration, ('__init__', 'apply')),
            (scoring.RhythmProfile, ('__init__', 'match')),
            (NeighborIndex, ('nearest', 'nearest_rows', '_vector', '_explain', '_explain_many')),
            (V2Neighbors, ('nearest',)),
        ):
            for name in names:
                label = owner.__name__.split('.')[-1] + '.' + name
                timed = profile.timed(getattr(owner, name), label, count_rows=name == '_explain_many')
                hooks.enter_context(patch.object(owner, name, timed))
        report = {}
        with profile.span('execute'):
            yield report
        records = os.pread(fd, os.fstat(fd).st_size, 0)
        children.extend(json.loads(line) for line in records.splitlines())
        children.sort(key=lambda row: row['startNs'])
        report.update(parent=profile.record(), children=children, fallback=profile.fallback)


def install():
    from taiko_bot.portfolio import worker
    original = worker.execute

    def execute(request):
        with instrument() as report:
            material = original(request)
        return dict(profile=report, original=material)

    worker.execute = execute
    worker.main()


@contextmanager
def sample_memory(worker):
    """Sample from the driver only. Creating worker threads would disable fork."""
    from pathlib import Path
    from threading import Event, Thread

    stop = Event()
    counts = dict(samples=0, missed=0, peakPssKiB=None, maxChildren=0)

    def read(pid):
        with open(f'/proc/{pid}/smaps_rollup') as source:
            for line in source:
                if line.startswith('Pss:'):
                    return int(line.split()[1])
        raise ValueError('no Pss')

    def sample():
        while not stop.wait(.3):
            process = worker.process
            if not process:
                continue
            pid = process.pid
            try:
                ids = Path(f'/proc/{pid}/task/{pid}/children').read_text().split()
                total = read(pid) + sum(read(child) for child in ids)
            except (OSError, ValueError):
                counts['missed'] += 1
                continue
            counts['samples'] += 1
            counts['maxChildren'] = max(counts['maxChildren'], len(ids))
            counts['peakPssKiB'] = max(counts['peakPssKiB'] or 0, total)

    thread = Thread(target=sample, daemon=True)
    thread.start()
    try:
        yield counts
    finally:
        stop.set()
        thread.join()
