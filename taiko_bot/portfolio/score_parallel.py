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


def _isolated_worker():
    # Check native threads too: Python's threading module cannot see BLAS pools.
    if not _active.get() or gc.get_freeze_count() or multiprocessing.current_process().daemon:
        return False
    try:
        return len(os.listdir('/proc/self/task')) == 1
    except (AttributeError, OSError):
        return False


def _can_fork():
    if not hasattr(os, 'memfd_create') or not _isolated_worker():
        return False
    try:
        return len(os.sched_getaffinity(0)) > 1
    except (AttributeError, OSError):
        return False


@contextmanager
def evidence_collection():
    """Avoid scanning a live JSON graph repeatedly while constructing its immutable copy."""
    if not gc.isenabled() or not _isolated_worker():
        yield
        return
    gc.disable()
    try:
        yield
    finally:
        gc.enable()
        gc.collect()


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


def _parallel(contexts, compute, timeout, workers):
    ctx = multiprocessing.get_context('fork')
    deadline = monotonic() + timeout
    jobs = []
    with ExitStack() as stack:
        # Avoid dirtying the public catalog in each child's GC scans. Keep
        # normal collections enabled and restore the worker on every exit.
        gc.freeze()
        stack.callback(gc.unfreeze)
        for i in range(workers):
            assigned = contexts[i::workers]
            # Large results can fill a pipe before join. Each child writes
            # independently to RAM, so a stalled writer cannot block a read.
            output = stack.enter_context(os.fdopen(os.memfd_create('score-split'), 'w+b'))
            process = ctx.Process(target=_write_splits, args=(compute, assigned, output))
            process.start()
            stack.callback(_reap, process)
            jobs.append((process, output, assigned))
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


def score_splits(contexts, compute, *, timeout=120):
    if len(contexts) > 1 and _can_fork():
        try:
            workers = min(len(contexts), worker_count())
            if workers > 1:
                return _parallel(contexts, compute, timeout, workers)
        except (OSError, RuntimeError, ValueError, EOFError, pickle.PickleError) as error:
            LOG.warning('Recomputing all score splits serially (%s)', type(error).__name__)
    result = {}
    for context in contexts:
        result.update(compute(context))
    return result
