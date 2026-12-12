"""Reconcile an observation left behind by a writer that only knew batches."""
from typing import NamedTuple

from taiko_store.publication import PublicationError
from taiko_store import practice_evidence
from .acceptance import digest


class Position(NamedTuple):
    sequence: int | None
    snapshot: str
    fingerprint: str


def positions(db):
    """Return the observation, latest selected version and whether it consumed the observation."""
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='publication_head'").fetchone():
        return None, None, False
    row = db.execute('SELECT sequence,snapshot,fingerprint FROM publication_head').fetchone()
    if not row:
        return None, None, False
    observed = Position(*row)
    row = db.execute('SELECT sequence,snapshot,fingerprint FROM batches ORDER BY rowid DESC LIMIT 1').fetchone()
    if not row:
        raise ValueError('observation without a selected batch')
    selected = Position(*row)
    if observed.snapshot == selected.snapshot:
        if observed != selected:
            raise ValueError('conflicting publication identity')
        return observed, selected, True
    if observed.sequence is None or selected.sequence is None:
        # Standalone, unsequenced ledgers cannot establish a newer selection.
        return observed, selected, False
    if observed.sequence == selected.sequence:
        raise ValueError('conflicting publication sequence')
    if observed.sequence > selected.sequence:
        return observed, selected, False
    conflict = db.execute(
        'SELECT 1 FROM batches WHERE (sequence=? OR snapshot=?) AND '
        '(sequence IS NOT ? OR snapshot<>? OR fingerprint<>?) LIMIT 1',
        (observed.sequence, observed.snapshot, *observed)).fetchone()
    if conflict:
        raise ValueError('conflicting historical publication')
    return observed, selected, True


def retire(db):
    db.execute('DELETE FROM publication_head')
    db.execute('DELETE FROM prepared_pool')


def _verify_chain(source, observed, selected):
    """Follow verified native parents, including the durable journal across GC."""
    view = source.reader()
    if not view.manifest or view.manifest['sequence'] < selected.sequence:
        raise PublicationError('selected batch is ahead of the native source')
    while True:
        manifest = view.manifest
        sequence = manifest['sequence']
        if sequence in (selected.sequence, observed.sequence):
            expected = selected if sequence == selected.sequence else observed
            if (manifest['commitId'] != expected.snapshot or digest(view.decoded()) != expected.fingerprint):
                raise PublicationError('batch identity differs from the native publication')
        if sequence == observed.sequence:
            return
        parent = manifest.get('previousCommitId')
        if not parent:
            raise PublicationError('missing publication parent')
        if sequence == observed.sequence + 1 and parent != observed.snapshot:
            raise PublicationError('different observation lineage')
        try:
            view = view.parent(max_metadata_bytes=32 * 1024**2)
        except FileNotFoundError:
            # Even after collection the last retained child authenticates its parent ID.
            if sequence == observed.sequence + 1:
                return
            chain = practice_evidence.read(source, observed.sequence, observed.snapshot, sequence - 1, set())
            if not chain or chain[-1][0]['commitId'] != parent:
                raise PublicationError('unverified publication gap during rollback recovery')
            for receipt, _ in chain:
                source._validate_manifest(receipt)
                if receipt['sequence'] == selected.sequence and receipt['commitId'] != selected.snapshot:
                    raise PublicationError('selected batch outside retained lineage')
            return


def reconcile(batches, source):
    """Verify before taking the writer. A concurrent advance must not lose its pool."""
    with batches._transaction(read=True) as db:
        old = positions(db)
    observed, selected, consumed = old
    if not consumed:
        return
    with source.shared():
        _verify_chain(source, observed, selected)
        with batches._transaction() as db:
            if positions(db) == old:
                retire(db)
