"""Catch up one enrolled account from immutable native Publication receipts."""
from contextlib import contextmanager
import os
from pathlib import Path

from taiko_store.publication import PublicationError, PublicationStore
from taiko_store.reader import ScoreReadView
from .acceptance import digest
from .batch import BatchStore, _time
from .publication_state import observe_publication
from .publication_recovery import reconcile
from .service import query


def _pending(store, cursor):
    latest = store.view()
    if not latest:
        return []
    if latest['sequence'] <= cursor[0]:
        if (latest['sequence'], latest['commitId']) != cursor:
            raise PublicationError('recommendation source no longer descends from the tracked Publication')
        return []
    pending = [latest]
    while pending[-1]['sequence'] > cursor[0]+1:
        child = pending[-1]
        try:
            parent = store._read_json(store.commits/(child['previousCommitId']+'.json'))
        except FileNotFoundError:
            break  # Retention gap. The next comparison spans the available observations.
        store._validate_manifest(parent)
        if parent['commitId']!=child['previousCommitId'] or parent['sequence']+1!=child['sequence']:
            raise PublicationError('invalid recommendation source lineage')
        pending.append(parent)
    oldest = pending[-1]
    if oldest['sequence'] == cursor[0]+1 and oldest['previousCommitId'] != cursor[1]:
        raise PublicationError('different recommendation Publication lineage')
    return [(v['sequence'],v['commitId']) for v in reversed(pending)]


def catch_up(root, userdata, songs, player, through=None):
    batches = BatchStore(root,player)
    cursor = batches.cursor()
    if cursor is None:
        return
    base = Path(userdata)/'.taiko-publications'/player
    if os.getenv('TAIKO_DA2_RUN_ID') is None and not (base/'committed.json').is_file():
        return
    store = PublicationStore(userdata, player, read_only=True)
    reconcile(batches, store)
    with store.shared():
        pending = _pending(store,cursor)
    for sequence, commit in pending:
        if through is not None and sequence >= through:
            break
        # The Bot request/another process can have consumed this notification.
        if batches.cursor()[0] >= sequence:
            continue
        with store.shared():
            try:
                manifest = store._read_json(store.commits/(commit+'.json'))
                store._validate_manifest(manifest)
                if manifest['commitId']!=commit or manifest['sequence']!=sequence:
                    raise PublicationError('incorrect recommendation source identity')
                view = ScoreReadView(store,manifest,store._lease_token)
                current = view.decoded()
            except FileNotFoundError:
                continue
        observe_publication(batches, dict(commitId=commit, sequence=sequence), digest(current), current, _time())
    if through is None:
        # Also resume a committed observation after restart or worker failure.
        return batches.pending_publication()


class Superseded(ValueError):
    pass


def prepare_latest(root, userdata, songs, player, expected):
    """Discard queued and completed jobs once a newer native commit exists."""
    if BatchStore(root, player).pending_publication() != expected:
        return False  # Foreground selection already consumed this notification.
    store = PublicationStore(userdata, player, read_only=True)

    @contextmanager
    def guard():
        with store.shared():
            latest = store.view()
            if not latest or (latest['sequence'], latest['commitId']) != expected:
                raise Superseded('publication advanced')
            yield latest

    try:
        with guard() as manifest:
            view = ScoreReadView(store, manifest, store._lease_token)
            current = view.decoded()
            observed = view.file_times('current')['mtime']
        publication = dict(sequence=expected[0], commitId=expected[1])
        query(root, player, publication, current, songs, observed, 'publication', publication_guard=guard)
    except Superseded:
        return False
    return True
