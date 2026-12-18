"""Run independent family splits inside the single-threaded calculation worker."""
from contextlib import contextmanager, ExitStack
from contextvars import ContextVar
import gc
import logging
import multiprocessing
import os
import pickle
from time import monotonic

from .score_capacity import worker_count

_active = ContextVar('score_worker', default=False)
LOG = logging.getLogger(__name__)


@contextmanager
def calculation_process():
    token = _active.set(True)
    try:
        yield
    finally:
        _active.reset(token)


def _can_fork():
    # Check native threads too: Python's threading module cannot see BLAS pools.
    if (not _active.get() or not hasattr(os, 'memfd_create') or gc.get_freeze_count()
            or multiprocessing.current_process().daemon):
        return False
    try:
        return len(os.sched_getaffinity(0)) > 1 and len(os.listdir('/proc/self/task')) == 1
    except (AttributeError, OSError):
        return False


def _write_splits(compute, contexts, output):
    try:
        # Only the parent and its own forked children have this anonymous file.
        for context in contexts:
            pickle.dump(compute(context), output, protocol=pickle.HIGHEST_PROTOCOL)
        output.flush()
    except BaseException:
        # Do not forward exception text or partial predictions to the worker.
        raise SystemExit(1) from None


def _reap(process):
    if process.is_alive():
        process.kill()
    process.join()
    process.close()


def _assign(contexts, workers, costs):
    if not costs:
        return [contexts[i::workers] for i in range(workers)]
    jobs = [[] for _ in range(workers)]
    load = [0] * workers
    for key in sorted(contexts, key=costs.get, reverse=True):
        i = min(range(workers), key=load.__getitem__)
        jobs[i].append(key)
        load[i] += max(1, costs[key])
    return jobs


def _parallel(contexts, compute, timeout, workers, costs, parent):
    ctx = multiprocessing.get_context('fork')
    deadline = monotonic() + timeout
    jobs = []
    with ExitStack() as stack:
        # Avoid dirtying the public catalog in each child's GC scans. Keep
        # normal collections enabled and restore the worker on every exit.
        gc.freeze()
        stack.callback(gc.unfreeze)
        for assigned in _assign(contexts, workers, costs):
            # Large results can fill a pipe before join. Each child writes
            # independently to RAM, so a stalled writer cannot block a read.
            output = stack.enter_context(os.fdopen(os.memfd_create('score-split'), 'w+b'))
            process = ctx.Process(target=_write_splits, args=(compute, assigned, output))
            process.start()
            stack.callback(_reap, process)
            jobs.append((process, output, assigned))
        parent()
        splits = {}
        for process, output, assigned in jobs:
            process.join(max(0, deadline - monotonic()))
            if process.exitcode is None:
                raise TimeoutError('score split timed out')
            if process.exitcode:
                raise ChildProcessError('score split failed')
            output.seek(0)
            for context in assigned:
                splits[context] = pickle.load(output)
        result = {}
        for context in contexts:
            result.update(splits[context])
        return result


def score_splits(contexts, compute, *, timeout=120, costs=None, prepare=None, large_batch=False):
    # A failed child may force a complete serial replay. The parent's independent
    # read must neither run twice nor have its own exception mistaken for a crash.
    started = finished = False

    def parent():
        nonlocal started, finished
        if prepare is not None and not started:
            started = True
            prepare()
            finished = True

    if len(contexts) > 1 and _can_fork():
        try:
            workers = min(len(contexts), worker_count(large_batch=True) if large_batch else worker_count())
            if workers > 1:
                return _parallel(contexts, compute, timeout, workers, costs, parent)
        except (OSError, RuntimeError, ValueError, EOFError, pickle.PickleError) as error:
            if started and not finished:
                raise
            LOG.warning('Recomputing all score splits serially (%s)', type(error).__name__)
    parent()
    result = {}
    for context in contexts:
        result.update(compute(context))
    return result
