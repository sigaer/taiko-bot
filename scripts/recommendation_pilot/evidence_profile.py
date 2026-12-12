"""QA-only parent probes for the evidence attachment tail of score_charts."""
from collections import Counter, defaultdict
from collections.abc import Mapping
from contextlib import contextmanager
import gc
from time import perf_counter_ns
from unittest.mock import patch

from taiko_bot.portfolio import contracts, frozen_mapping as fm, score_inputs

# Never export input keys. These names describe schema positions, not user data.
ROOT = {'row', 'personal_rhythm', 'decision', 'prediction', 'rhythm'}
DECISION = {'personalRhythm', 'quality', 'targets', 'explanation'}


def label(key, parent):
    if parent == 'decision':
        return 'decision.' + (key if key in DECISION else 'other')
    return key if key in ROOT else 'other'


def partition(spans):
    """Disjoint wall time. GC can pause any branch, regardless of what allocated."""
    if not spans:
        return {}
    net = {k: v['wallNs'] - v['gcNs'] for k, v in spans.items()}
    parts = {k: v for k, v in net.items() if k not in ('decision', 'chartReplace', 'attachment')}
    parts['decisionShell'] = net.get('decision', 0) - sum(v for k, v in net.items() if k.startswith('decision.'))
    parts['chartShell'] = net.get('chartReplace', 0) - sum(net.get(k, 0) for k in ROOT | {'other'})
    parts['gc'] = spans['attachment']['gcNs']
    parts['assembly'] = spans['attachment']['wallNs'] - sum(parts.values())
    return parts


class EvidenceProbe:
    def __init__(self, mode):
        if mode not in ('time', 'count'):
            raise ValueError('unknown evidence probe')
        self.mode = mode
        self.active = False
        self.spans = defaultdict(Counter)
        self.gc = defaultdict(Counter)
        self.paused = 0
        self.charts = 0
        self.counts = defaultdict(Counter)
        self.rhythm = Counter()
        self.freeze = fm.freeze
        self.replace = score_inputs.replace
        self.plain = contracts.plain
        self.decisions = score_inputs._decisions

    def collect(self, phase, info):
        if not self.active:
            return
        if phase == 'start':
            self.gc_start = perf_counter_ns()
        else:
            elapsed = perf_counter_ns() - self.gc_start
            self.paused += elapsed
            self.gc[info['generation']].update(calls=1, wallNs=elapsed, collected=info['collected'])

    def begin(self):
        self.start = perf_counter_ns()
        self.start_gc = self.paused
        self.active = True

    def after_scoring(self, *args, **kwargs):
        result = self.decisions(*args, **kwargs)
        self.begin()
        return result

    def add(self, name, start, paused):
        self.spans[name].update(calls=1, wallNs=perf_counter_ns()-start, gcNs=self.paused-paused)

    def copy(self, value):
        if not self.active:
            return self.plain(value)
        # Recursive calls use the unmodified implementation.
        contracts.plain = self.plain
        try:
            start, paused = perf_counter_ns(), self.paused
            result = self.plain(value)
            self.add('plain', start, paused)
            return result
        finally:
            contracts.plain = self.copy

    def children(self, mapping, parent):
        # FrozenMapping iterates dict.items() in insertion order. Only intercept
        # the immediate children; deeper calls run at their original cost.
        items = iter(mapping.items())

        def child(value, *args):
            key, expected = next(items)
            if value is not expected:
                raise AssertionError('unexpected evidence traversal')
            name = label(key, parent)
            descend = name == 'decision' and type(value) is dict
            restore = fm.freeze
            fm.freeze = self.children(value, name) if descend else self.freeze
            try:
                start, paused = perf_counter_ns(), self.paused
                result = self.freeze(value, *args)
                self.add(name, start, paused)
                return result
            finally:
                fm.freeze = restore

        return child

    def count(self, evidence):
        # Separate diagnostic traversal. The input graph stays alive for this
        # chart, so ids cannot be reused. Do not retain references across charts.
        seen = set()

        def visit(value, name):
            group = self.counts[name]
            group['visits'] += 1
            if isinstance(value, fm.FrozenMapping):
                group['alreadyFrozen'] += 1
                return
            if type(value) is dict or isinstance(value, Mapping):
                group['mappings'] += 1
                items = value.items()
            elif isinstance(value, (tuple, list)):
                group['lists' if isinstance(value, list) else 'tuples'] += 1
                items = enumerate(value)
            else:
                group['leaves'] += 1
                return
            group['containers'] += 1
            if id(value) in seen:
                group['revisits'] += 1
            else:
                seen.add(id(value))
                group['unique'] += 1
            for key, item in items:
                visit(item, label(key, name) if name in ('root', 'decision') else name)

        visit(evidence, 'root')
        del visit  # Break the recursive closure so the per-chart set dies immediately.
        inner = (evidence.get('decision') or {}).get('personalRhythm')
        outer = evidence.get('personal_rhythm')
        if inner is not None and outer is not None:
            self.rhythm['sameObject' if inner is outer else 'equalCopy' if inner == outer else 'different'] += 1

    def attach(self, obj, **changes):
        evidence = changes.get('evidence')
        if not self.active:
            return self.replace(obj, **changes)
        if isinstance(obj, contracts.ChartContext) and evidence is not None:
            self.charts += 1
            if self.mode == 'count':
                self.count(evidence)
                return self.replace(obj, **changes)
            # contracts.freeze is a bound import. The module global below is
            # resolved only by nested freeze calls, starting at evidence items.
            if not isinstance(obj.record, fm.FrozenMapping) or type(evidence) is not dict:
                raise AssertionError('unexpected ChartContext shape')
            fm.freeze = self.children(evidence, 'root')
            try:
                start, paused = perf_counter_ns(), self.paused
                result = self.replace(obj, **changes)
                self.add('chartReplace', start, paused)
                return result
            finally:
                fm.freeze = self.freeze
        if isinstance(obj, contracts.PlayerSnapshot):
            start, paused = perf_counter_ns(), self.paused
            result = self.replace(obj, **changes)
            self.active = False
            if self.mode == 'time':
                self.add('snapshotReplace', start, paused)
                self.add('attachment', self.start, self.start_gc)
            return result
        return self.replace(obj, **changes)

    def report(self):
        if self.active:
            raise AssertionError('incomplete evidence attachment')
        result = dict(mode=self.mode, charts=self.charts)
        if self.mode == 'count':
            total = Counter()
            for group in self.counts.values():
                total.update(group)
            return dict(result, branches=self.counts, totals=total, rhythmPairs=self.rhythm)
        return dict(result, spans=self.spans, gc=self.gc, exclusiveNs=partition(self.spans))


@contextmanager
def instrument(mode):
    probe = EvidenceProbe(mode)
    with patch.object(score_inputs, '_decisions', probe.after_scoring), \
            patch.object(score_inputs, 'replace', probe.attach):
        if mode == 'time':
            gc.callbacks.append(probe.collect)
        try:
            with patch.object(contracts, 'plain', probe.copy if mode == 'time' else contracts.plain):
                yield probe
        finally:
            if mode == 'time':
                gc.callbacks.remove(probe.collect)


def install(mode):
    from taiko_bot.portfolio import worker
    original = worker.execute

    def execute(request):
        with instrument(mode) as probe:
            material = original(request)
        return dict(profile=probe.report(), original=material)

    worker.execute = execute
    worker.main()
