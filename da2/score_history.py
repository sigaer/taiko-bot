"""History is read from the slim snapshot table under the source lease.

The current manifest already lists visible history observations.  New writes
append snapshots and set their visibility atomically in the repository; no
old history_recovery/history_snapshot/tombstone table is consulted here.
"""


def read_index(repo, receipt):
    return receipt, {}


def read_bytes(repo, key, ref):
    from hashlib import sha256
    from .slim.repository import read_object

    raw = read_object(repo.cursor, repo.identity, ref["sha256"])
    if len(raw) != ref["bytes"] or sha256(raw).hexdigest() != ref["sha256"]:
        raise ValueError("History snapshot mismatch")
    return raw


def record_removals(repo, commit, replace, changes):
    # Visibility and explicit removals are applied by write_publication in the
    # same transaction as the snapshot rows.
    return None
