"""One private RecommendationBatch query against an identified score Publication."""
from contextlib import ExitStack, contextmanager
from contextvars import ContextVar
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from .acceptance import digest
from .batch import BatchStore
from .inputs import shelf
from . import policy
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
    # Use the same candidate package as this host, even when running from a source checkout.
    code_root = Path(__file__).resolve().parents[2]
    loader = ("import runpy,sys;sys.path.insert(0,sys.argv[1]);"
              "runpy.run_module('taiko_bot.portfolio.worker',run_name='__main__')")
    # Calculations change the fixed-IPS Core policy only inside their own interpreter.
    # Limit simultaneous cold starts across the center Bot's users and processes.
    with ExitStack() as stack:
        with phase('recommendation.calculation_wait'):
            stack.enter_context(_calculation_slot(root))
        with phase('recommendation.calculation'):
            result = subprocess.run([sys.executable,'-I','-B','-c',loader,str(code_root)],
                                    input=json.dumps(request,ensure_ascii=False).encode(),stdout=subprocess.PIPE,
                                    check=True,timeout=900)
    return json.loads(result.stdout)


def query(root, player, publication, current, songs, observed_at, operation='query', verify=None, previous_families=()):
    store = BatchStore(root,player)
    if operation=='publication' and store.cursor() is None:
        return None
    fingerprint = digest(current)
    version = policy.selected()
    key = policy.material_key(root, player, songs) if version == policy.R3 else None

    def build():
        if version == policy.LEGACY:
            return calculate(root,player,publication['commitId'],fingerprint,current,songs,observed_at)
        result = calculate(root,player,publication['commitId'],fingerprint,current,songs,observed_at,version=version)
        if policy.material_key(root, player, songs) != key:
            raise ValueError('recommendation inputs changed while building pool')
        return result
    return store.query(publication['commitId'], fingerprint, current, build, operation=operation,
                       sequence=publication['sequence'], policy_version=version, material_key=key,
                       eligible=shelf(songs, version), verify=verify, previous_families=previous_families)
