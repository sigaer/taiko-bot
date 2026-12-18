"""Read-only service grants over the same native Publication and frozen Bot batch."""
from contextlib import contextmanager, ExitStack
from dataclasses import dataclass, field
from pathlib import Path
import re

from taiko_store.publication import PublicationStore

from .acceptance import digest
from .batch import BatchStore
from .inputs import shelf

_ISSUER = object()


class ViewerReadError(Exception):
    def __init__(self, status, code, message):
        self.status, self.code, self.message = status, code, message
        super().__init__(code)


@dataclass(frozen=True)
class ViewerReadGrant:
    """Request-local capability, never accepted from HTTP or serialized to a client.

    The service credential authorizes only this bridge. Viewer owns end-user
    visibility checks; this capability binds that trusted request to one native
    account, verified Publication, decoded fingerprint and still-live read lease.
    """
    player_id: str
    publication_id: str
    sequence: int
    fingerprint: str
    _view: object = field(repr=False)
    _scores: dict = field(repr=False)
    _authorize: object = field(repr=False)
    _issuer: object = field(repr=False)

    def verify(self, player_id):
        self._authorize()  # Recheck server credential, including rotation/revocation.
        if self._issuer is not _ISSUER or player_id != self.player_id:
            raise PermissionError('Viewer grant identity mismatch')
        # The native reader validates manifest identity, object hashes and lease.
        if (self._view.store.identity != player_id or
                self._view.publication != dict(commitId=self.publication_id, sequence=self.sequence) or
                self._view.store.reader().publication != self._view.publication or
                digest(self._scores) != self.fingerprint):
            raise PermissionError('Viewer grant Publication mismatch')


    def includes(self, snapshot, sequence):
        """Only carry an acknowledged sheet forward along this account's score history."""
        if type(sequence) is not int or not 0 < sequence < self.sequence:
            return False
        repo = self._view.store.repository
        with repo.read_command():
            repo.cursor.execute("""SELECT 1 FROM da2_slim.score_snapshot
              WHERE source_id=%s AND payload->'origin'->>'commit_id'=%s
                AND (payload->'origin'->>'sequence')::bigint=%s
              LIMIT 1""", (repo.identity, snapshot, sequence))
            return repo.cursor.fetchone() is not None

    def standing(self, actions, baseline, delivery, policy_version):
        """Project current measurements without writing outcomes or reading the reward ledger."""
        from taiko_bot.practice_status import current_values
        from . import policy
        from .outcomes import observe, settle, _same_lineage
        from .batch import _time

        current = observe(self._scores, {a['chart_id'] for a in actions},
                          require_unique=True, r3=policy_version == policy.R3)
        visible = [a for a in actions if a['chart_id'] in baseline
                   and _same_lineage(baseline[a['chart_id']], current[a['chart_id']])
                   and current[a['chart_id']]['sourceAccount'] == self.player_id
                   and not current[a['chart_id']]['topology']
                   and current[a['chart_id']]['state'] != 'ambiguous']
        values = current_values(visible, current)
        # Specialist goals require evidence of a play after the delivery.
        practice = [dict(a, deliveredAt=delivery['at']) for a in visible if a['module'] == 'specialist']
        if practice:
            batch = dict(playerId=self.player_id, batchId=delivery['batch'], deliveredActions=practice,
                         policyVersion=policy_version)
            for event in settle(batch, baseline, current, self.publication_id, _time()):
                if event['eventType'] == 'AttemptRecorded' and event['payload'].get('attempted') is True:
                    values[event['actionId']] = dict(state='achieved')
        return [dict(a, _standing=values.get(a['actionId'], {})) for a in visible]


class ViewerReader:
    def __init__(self, batch_root, userdata_root, songs_root):
        self.batch_root = Path(batch_root)
        self.userdata_root = Path(userdata_root)
        self.songs_root = Path(songs_root)

    @contextmanager
    def grant(self, player_id, authorize):
        authorize()
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', player_id):
            raise ViewerReadError(400, 'INVALID_ID', 'Invalid Taiko account identity.')
        with ExitStack() as stack:
            try:
                source = PublicationStore(self.userdata_root, player_id, read_only=True, lock_timeout=2)
                stack.enter_context(source.shared())
                view = source.reader()
                publication = view.publication
                if publication is None:
                    raise ViewerReadError(404, 'PUBLICATION_NOT_FOUND', 'No current native Publication.')
                scores = view.decoded()
                grant = ViewerReadGrant(player_id, publication['commitId'], publication['sequence'],
                                        digest(scores), view, scores, authorize, _ISSUER)
                grant.verify(player_id)
            except FileNotFoundError as error:
                raise ViewerReadError(404, 'PUBLICATION_NOT_FOUND', 'No current native Publication.') from error
            yield grant
            grant.verify(player_id)

    def read(self, player_id, authorize, *, batch_id=None, action_id=None, evidence=False):
        with self.grant(player_id, authorize) as grant:
            store = BatchStore(self.batch_root, player_id)
            if not store.exists() or store.cursor() is None:
                raise ViewerReadError(404, 'BATCH_NOT_FOUND', 'No recommendation batch exists.')
            def eligible(policy_version, song_ids=None):
                return shelf(self.songs_root, policy_version, song_ids=song_ids)
            sheet = store.current_display(grant.publication_id, grant.fingerprint, eligible,
                                          sequence=grant.sequence, grant=grant)
            if sheet is None:
                raise ViewerReadError(409, 'PUBLICATION_MISMATCH',
                                      'The batch does not match the current Publication. Retry after Bot catch-up.')
            if batch_id is None:
                result = sheet
            else:
                if sheet.batch_id != batch_id or action_id not in sheet.action_ids:
                    raise ViewerReadError(404, 'ACTION_NOT_VISIBLE', 'No such current visible batch action.')
                try:
                    result = store.viewer_detail(batch_id, action_id, grant=grant, eligible=eligible, evidence=evidence)
                except KeyError as error:
                    raise ViewerReadError(404, 'ACTION_NOT_VISIBLE',
                                          'No such current visible batch action.') from error
            grant.verify(player_id)
            return result
