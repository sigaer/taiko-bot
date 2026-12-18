"""One private RecommendationBatch query against an identified score Publication."""
from contextlib import ExitStack, contextmanager, nullcontext
from contextvars import ContextVar
import fcntl
import os
from pathlib import Path
import time

from .acceptance import digest
from .batch import BatchStore
from .inputs import shelf
from . import policy
from .calculation_worker import calculate as calculate_material
from taiko_bot.runtime.request_timing import phase

# Set while a player is waiting on the result. Background Publication catch-up
# leaves it unset, so its precomputation yields the calculation slot to players.
_INTERACTIVE = ContextVar('recommendation_interactive', default=False)
BACKGROUND_RETRY = 0.5


@contextmanager
def interactive():
    token = _INTERACTIVE.set(True)
    try:
        yield
    finally:
        _INTERACTIVE.reset(token)


def _lock_file(path):
    return os.fdopen(os.open(path, os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW, 0o600), 'rb')


@contextmanager
def _calculation_slot(root):
    """One cold calculation at a time across the center Bot, players first.

    A waiting player holds the priority file shared. Background work needs it
    exclusively, and only for a non-blocking attempt on the slot, so it never
    queues ahead of a player. A build already running is not interrupted.
    """
    if 'TAIKO_DA2_RUN_ID' in os.environ:
        from da2.growth import calculation_slot
        with calculation_slot(_INTERACTIVE.get(), BACKGROUND_RETRY):
            yield
        return
    root = Path(root)
    with _lock_file(root/'calculation.priority') as priority, _lock_file(root/'calculation.lock') as lock:
        if _INTERACTIVE.get():
            fcntl.flock(priority, fcntl.LOCK_SH)
            fcntl.flock(lock, fcntl.LOCK_EX)
        else:
            while True:
                fcntl.flock(priority, fcntl.LOCK_EX)
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX|fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    pass
                finally:
                    fcntl.flock(priority, fcntl.LOCK_UN)
                time.sleep(BACKGROUND_RETRY)
        yield


def calculate(root, player, publication, fingerprint, current, songs, observed_at, *, version=policy.LEGACY):
    request = dict(root=str(root),player=player,publication=publication,fingerprint=fingerprint,
                   policy=version,current=current,songs=str(songs),observed_at=observed_at)
    with phase('recommendation.calculation'):
        return calculate_material(request)


@contextmanager
def _slot(root, background):
    with ExitStack() as stack:
        if not background:
            stack.enter_context(interactive())
        with phase('recommendation.calculation_wait'):
            stack.enter_context(_calculation_slot(root))
        yield


def query(root, player, publication, current, songs, observed_at, operation='query', verify=None,
          previous_families=(), *, publication_guard=nullcontext):
    store = BatchStore(root, player)
    background = operation == 'publication'
    if background and store.cursor() is None:
        return None
    fingerprint = digest(current)
    version = policy.selected()
    key = policy.material_key(root, player, songs) if version == policy.R3 else None

    @contextmanager
    def guard():
        # Check after waiting, and again after calculation. A native reader
        # lease covers the final SQLite commit, never the expensive build.
        with publication_guard():
            if (policy.selected() != version or
                    version == policy.R3 and policy.material_key(root, player, songs) != key):
                raise ValueError('recommendation inputs changed while preparing pool')
            yield

    def build():
        if verify:
            verify()  # The foreground request may have waited behind a different version.
        return calculate(root, player, publication['commitId'], fingerprint, current, songs, observed_at,
                         version=version)

    return store.query(publication['commitId'], fingerprint, current, build, operation=operation,
                       sequence=publication['sequence'], policy_version=version, material_key=key,
                       eligible=None if background else shelf(songs, version), verify=verify,
                       previous_families=previous_families, slot=lambda: _slot(root, background), guard=guard)
