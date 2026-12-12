"""Run independent family splits inside the single-threaded calculation worker."""
from contextlib import contextmanager, ExitStack
from contextvars import ContextVar
import gc
import logging
import multiprocessing
import os
import pickle
from time import monotonic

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


def _write_split(compute, context, output):
    try:
        # Only the parent and its own forked children have this anonymous file.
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


def _parallel(contexts, compute, timeout):
    ctx = multiprocessing.get_context('fork')
    deadline = monotonic() + timeout
    jobs = []
    with ExitStack() as stack:
        # Avoid dirtying the public catalog in each child's GC scans. Keep
        # normal collections enabled and restore the worker on every exit.
        gc.freeze()
        stack.callback(gc.unfreeze)
        for context in contexts:
            # Large results can fill a pipe before join. Each child writes
            # independently to RAM, so a stalled writer cannot block a read.
            output = stack.enter_context(os.fdopen(os.memfd_create('score-split'), 'w+b'))
            process = ctx.Process(target=_write_split, args=(compute, context, output))
            process.start()
            stack.callback(_reap, process)
            jobs.append((process, output))
        result = {}
        for process, output in jobs:
            process.join(max(0, deadline - monotonic()))
            if process.exitcode is None:
                raise TimeoutError('score split timed out')
            if process.exitcode:
                raise ChildProcessError('score split failed')
            output.seek(0)
            result.update(pickle.load(output))
        return result


def score_splits(contexts, compute, *, timeout=120):
    if len(contexts) > 1 and _can_fork():
        try:
            return _parallel(contexts, compute, timeout)
        except (OSError, RuntimeError, ValueError, EOFError, pickle.PickleError) as error:
            LOG.warning('Recomputing all score splits serially (%s)', type(error).__name__)
    result = {}
    for context in contexts:
        result.update(compute(context))
    return result
