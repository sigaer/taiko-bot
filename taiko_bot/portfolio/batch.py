"""Account-scoped recommendation batches. Each transaction locks just one player's file."""
from base64 import urlsafe_b64decode, urlsafe_b64encode
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
import stat
from uuid import uuid4

from .acceptance import digest
from taiko_bot.runtime.request_timing import trace_sqlite
from .batch_selection import DISPLAY_LIMIT, select, select_display, shortfalls, visible_tiers
from .contracts import QUOTAS
from . import policy
from . import practice_preferences

_ENV_MAKINA = object()
_METADATA = ('catalogRevision', 'cohortRevision', 'coreVersion', 'modelVersions', 'scoringAssumption')


def _json(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


def _time():
    return datetime.now(timezone.utc).isoformat()


def _latest(db):
    return db.execute('SELECT * FROM batches ORDER BY rowid DESC LIMIT 1').fetchone()


def _by_id(db, batch_id):
    row = db.execute('SELECT * FROM batches WHERE id=?', (batch_id,)).fetchone()
    if row is None:
        raise KeyError('unknown batch')
    return row


def evidence_revision(material):
    return dict(format=1, catalogRevision=material['catalogRevision'], cohortRevision=material['cohortRevision'])


def _pool(material):
    pool = material['candidatePool']
    by_id = {a['actionId']: a for a in pool}
    if (len(pool) != len(by_id) or any(not a['actionId'] or not a['chart_id'] or not a['family']
            or a['module'] not in QUOTAS for a in pool)):
        raise ValueError('invalid frozen candidate identity')
    return pool


def _record(db, event):
    db.execute('INSERT INTO events(batch,action,type,source,body) VALUES(?,?,?,?,?) '
               'ON CONFLICT(batch,action,type,source) DO NOTHING',
               (event['batchId'], event['actionId'], event['eventType'], event['sourceId'], _json(event)))


class BatchStore:
    def __init__(self, root, player_id, *, makina_root=_ENV_MAKINA):
        self.player_id = str(player_id)
        if not self.player_id:
            raise ValueError('missing player identity')
        encoded = urlsafe_b64encode(self.player_id.encode()).decode().rstrip('=')
        self.path = Path(root) / ('player-' + encoded + '.sqlite3')
        self.makina_root = os.getenv('TAIKO_MAKINA_STATE') if makina_root is _ENV_MAKINA else makina_root

    @classmethod
    def enrolled(cls, root):
        for path in Path(root).glob('player-*.sqlite3'):
            token = path.stem.removeprefix('player-')
            try:
                player = urlsafe_b64decode(token + '=' * (-len(token) % 4)).decode()
            except ValueError:
                continue
            if player and cls(root, player).path == path and path.is_file() and not path.is_symlink():
                yield player

    def cursor(self):
        if not self.exists():
            return None
        with self._transaction(read=True) as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='batches'").fetchone():
                return None
            row = db.execute('SELECT sequence,snapshot FROM batches ORDER BY rowid DESC LIMIT 1').fetchone()
            return (row['sequence'], row['snapshot']) if row else None

    def exists(self):
        return self.path.is_file() and not self.path.is_symlink()

    @contextmanager
    def _transaction(self, *, create=False, read=False):
        if create:
            self.path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
            # Opening and closing an already-open SQLite file in another thread
            # can release this process's POSIX database locks.
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_RDWR | os.O_NOFOLLOW, 0o600)
            except FileExistsError:
                pass
            else:
                os.close(fd)
        if self.path.is_symlink():
            raise ValueError('invalid player batch path')
        mode = 'ro' if read else 'rw'
        db = sqlite3.connect(self.path.absolute().as_uri() + '?mode=' + mode, uri=True, timeout=900)
        trace_sqlite(db)
        db.row_factory = sqlite3.Row
        try:
            db.execute('BEGIN' if read else 'BEGIN IMMEDIATE')
            if create:
                db.execute('CREATE TABLE IF NOT EXISTS batches(id TEXT PRIMARY KEY, snapshot TEXT NOT NULL, '
                           'fingerprint TEXT NOT NULL, sequence INTEGER, material TEXT NOT NULL, '
                           'baseline TEXT NOT NULL, state TEXT NOT NULL)')
                db.execute('CREATE INDEX IF NOT EXISTS batches_snapshot ON batches(snapshot)')
                db.execute('CREATE TABLE IF NOT EXISTS events(batch TEXT NOT NULL, action TEXT NOT NULL, '
                           'type TEXT NOT NULL, source TEXT NOT NULL, body TEXT NOT NULL, '
                           'PRIMARY KEY(batch,action,type,source))')
            yield db
            db.commit()
        finally:
            db.close()  # Rolls back an interrupted build, verification or settlement.

    def _event(self, batch, action, name, source, timestamp, payload):
        return dict(eventType=name, playerId=self.player_id, batchId=batch, actionId=action['actionId'],
                    chartId=action['chart_id'], module=action['module'], timestamp=timestamp,
                    sourceId=source, payload=payload)

    @staticmethod
    def _deliveries(db, batch_id):
        rows = db.execute("SELECT body FROM events WHERE batch=? AND type='RecommendationDelivered' "
                          "ORDER BY rowid", (batch_id,))
        return [json.loads(row[0]) for row in rows]

    def _view(self, db, row, material, state):
        by_id = {a['actionId']: a for a in material['candidatePool']}
        actions = [by_id[k] for k in state['activeIds']]
        deliveries = self._deliveries(db, row['id'])
        return dict(material, playerId=self.player_id, batchId=row['id'], playerSnapshotId=row['snapshot'],
                    playerFingerprint=row['fingerprint'], activeActions=actions, shortfalls=shortfalls(actions),
                    displayActions=[by_id[k] for k in state['displayIds']],
                    rotationState=state, displayedHistory=[dict(actionId=e['actionId'], timestamp=e['timestamp'])
                                                           for e in deliveries],
                    displayLimits=state.get('displayLimits', {}))

    def _settle(self, db, row, current, source_id, timestamp, sequence):
        from .outcomes import observe, settle

        material, state = json.loads(row['material']), json.loads(row['state'])
        by_id = {a['actionId']: a for a in material['candidatePool']}
        excluded = set(state['invalidated'])
        delivered = [dict(by_id[e['actionId']], deliveredAt=e['timestamp'])
                     for e in self._deliveries(db, row['id']) if e['actionId'] not in excluded]
        if delivered:
            batch = dict(playerId=self.player_id, batchId=row['id'], playerSnapshotId=row['snapshot'],
                         deliveredActions=delivered,
                         missingPublications=max(0,sequence-row['sequence']-1)
                         if sequence is not None and row['sequence'] is not None else 0)
            after = observe(current, {a['chart_id'] for a in delivered}, r3=material.get('policyVersion') == policy.R3)
            for event in settle(batch, json.loads(row['baseline']), after, source_id, timestamp):
                _record(db, event)

    def _invalidate(self, db, row, pool, state, eligible, timestamp):
        if eligible is None:
            return False
        previous = set(state['invalidated'])
        removed = {a['actionId'] for a in pool if a['chart_id'] not in eligible} - previous
        if not removed:
            return False
        state['invalidated'] = sorted(previous | removed)
        state['activeIds'] = [k for k in state['activeIds'] if k not in removed]
        state['displayIds'] = [k for k in state['displayIds'] if k not in removed]
        if state.get('policyVersion') == policy.R3:
            remaining = set(state['displayIds'])
            state['displayTiers'] = visible_tiers([a for a in pool if a['actionId'] in remaining])
        delivered = {e['actionId'] for e in self._deliveries(db, row['id'])}
        superseded = removed & delivered
        for action in pool:
            if action['actionId'] in superseded:
                _record(db, self._event(row['id'], action, 'GoalSuperseded', row['snapshot'], timestamp,
                                        dict(reason='chart_delisted', sourcePublication=row['snapshot'])))
        return True

    @staticmethod
    def _choose_display(pool, state, previous_families=()):
        selector_state = state
        if previous_families:
            # Across Publications the last internal display may never have reached
            # the player. Translate the acknowledged families to this frozen pool.
            last = state.setdefault('lastShown', {})
            last.update(dict.fromkeys(previous_families, state['index']))
            previous_ids = [a['actionId'] for a in pool if a['family'] in previous_families]
            selector_state = dict(state, displayIds=previous_ids)
        actions = select_display(pool, selector_state)
        preferences = state.get('practicePreferences', practice_preferences.DEFAULT)
        state['displayLimits'] = (practice_preferences.limits(preferences, DISPLAY_LIMIT)
                                  if preferences != practice_preferences.DEFAULT else {})
        if state.get('policyVersion') == policy.R3:
            state['displayTiers'] = visible_tiers(actions)
        state['displayIds'] = [a['actionId'] for a in actions]
        state.setdefault('lastShown', {}).update({a['family']: state['index'] for a in actions})
        state['assignedIds'] = sorted(set(state['assignedIds']) | set(state['displayIds']))
        return actions

    def _rotate(self, db, row, pool, state, timestamp, previous_families):
        state['index'] += 1
        actions = self._choose_display(pool, state, previous_families)
        rotation_id = f"{row['id']}/rotation/{state['index']}"
        for action in actions:
            payload = dict(rotation=state['index'], sourcePublication=row['snapshot'], selected=True)
            _record(db, self._event(row['id'], action, 'RecommendationBatchRotated',
                                    rotation_id, timestamp, payload))

    def _create(self, db, snapshot, fingerprint, sequence, current, build, eligible, timestamp, prior, previous_families,
                policy_version, material_key, preferences):
        from .outcomes import carry_counter_epochs, observe

        result = build()
        if result.get('policyVersion', policy.LEGACY) != policy_version:
            raise ValueError('frozen pool policy differs from selected policy')
        pool = _pool(result)
        material = {key: result[key] for key in _METADATA}
        state = dict(index=0, assignedIds=[], invalidated=[], practicePreferences=preferences,
                     preferenceVersion=practice_preferences.VERSION)
        if policy_version != policy.LEGACY:
            timestamp = _time()
            pool, expiry = policy.current_evidence(pool, timestamp)
            material.update(policyVersion=policy_version, materialKey=material_key, evidenceValidUntil=expiry)
            state['policyVersion'] = policy_version
        material.update(generatedAt=timestamp, candidatePool=pool, evidenceRevision=evidence_revision(material))
        if eligible is not None:
            state['invalidated'] = [a['actionId'] for a in pool if a['chart_id'] not in eligible]
        if policy_version == policy.R3 and 'displayPolicy' in result:
            from .display_capacity import candidate_depth
            display = result['displayPolicy']
            if len(pool) != len(result['candidatePool']) or state['invalidated']:
                excluded = set(state['invalidated'])
                display = dict(display, candidateFamilies=candidate_depth(a for a in pool if a['actionId'] not in excluded))
            material['displayPolicy'] = state['displayPolicy'] = display
        chart_ids = prior.keys() | {a['chart_id'] for a in pool}
        baseline = carry_counter_epochs(prior, observe(current, chart_ids, r3=policy_version == policy.R3))
        batch_id = uuid4().hex
        row = dict(id=batch_id, snapshot=snapshot, fingerprint=fingerprint)
        state['activeIds'] = [a['actionId'] for a in select(pool, set(state['invalidated']))]
        self._choose_display(pool, state, previous_families)
        db.execute('INSERT INTO batches VALUES(?,?,?,?,?,?,?)',
                   (batch_id, snapshot, fingerprint, sequence, _json(material), _json(baseline), _json(state)))
        return self._view(db, row, material, state)

    def query(self, snapshot_id, fingerprint, current, build, *, operation='query', eligible=None,
              verify=None, sequence=None, previous_families=(), policy_version=policy.LEGACY, material_key=None):
        """Generate on first use or a new Publication only. A publication for an untracked account does no I/O."""
        if operation not in ('query', 'rotate', 'refresh', 'publication'):
            raise ValueError('unknown batch operation')
        if operation == 'publication' and not self.exists():
            return None
        if not snapshot_id or not fingerprint or (sequence is not None and (type(sequence) is not int or sequence < 0)):
            raise ValueError('invalid snapshot identity')
        if verify:
            verify()
        with self._transaction(create=True) as db:
            row = _latest(db)
            # Only an explicit rotation consumes newly saved settings. A new
            # Publication/background build inherits the last applied snapshot.
            preferences = (practice_preferences.saved(self.makina_root, self.player_id)
                           if row is None or operation == 'rotate' else
                           json.loads(row['state']).get('practicePreferences', dict(practice_preferences.DEFAULT)))
            timestamp = _time()
            same = row is not None and row['snapshot'] == snapshot_id
            if same and (row['fingerprint'] != fingerprint or
                         sequence is not None and row['sequence'] not in (None, sequence)):
                raise ValueError('conflicting publication identity')
            if row is not None and not same:
                known = db.execute('SELECT 1 FROM batches WHERE snapshot=? LIMIT 1', (snapshot_id,)).fetchone()
                if known or (sequence is not None and row['sequence'] is not None and sequence <= row['sequence']):
                    raise ValueError('superseded publication')
            material = json.loads(row['material']) if same else {}
            same_inputs = (same and material.get('policyVersion', policy.LEGACY) == policy_version
                           and material.get('materialKey') == material_key)
            expiry = material.get('evidenceValidUntil') if policy_version == policy.R3 else None
            if same_inputs and expiry and datetime.fromisoformat(timestamp) > datetime.fromisoformat(expiry):
                same_inputs = False
            if not same_inputs:
                if row is not None and not same:
                    # Policy changes can freeze several independent batches on one
                    # Publication. Compare each delivered baseline to the next one.
                    for prior_row in db.execute('SELECT * FROM batches WHERE snapshot=?', (row['snapshot'],)):
                        self._settle(db, prior_row, current, snapshot_id, timestamp, sequence)
                prior = json.loads(row['baseline']) if row is not None else {}
                result = self._create(db, snapshot_id, fingerprint, sequence, current, build, eligible, timestamp, prior,
                                      previous_families, policy_version, material_key, preferences)
            else:
                state = json.loads(row['state'])
                pool = material['candidatePool']
                upgrade = 'displayIds' not in state
                if upgrade:
                    self._choose_display(pool, state)
                changed = self._invalidate(db, row, pool, state, eligible, timestamp) or upgrade
                if operation == 'rotate':
                    state['practicePreferences'] = preferences
                    state['preferenceVersion'] = practice_preferences.VERSION
                    self._rotate(db, row, pool, state, timestamp, previous_families)
                    changed = True
                if changed:
                    db.execute('UPDATE batches SET state=? WHERE id=?', (_json(state), row['id']))
                result = self._view(db, row, material, state)
            if verify:
                verify()
            captured_sequence = row['sequence'] if same else sequence
        if self.makina_root:
            from .makina_display import record_displays
            record_displays(self.makina_root, self.player_id, result, captured_sequence)
        return result

    def _current_display_batch(self, snapshot_id, fingerprint, eligible, *, sequence=None, evidence_action=None):
        """Read just the current, still-offered display actions without recording a delivery."""
        if not self.exists():
            return None
        with self._transaction(read=True) as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='batches'").fetchone():
                return None
            row = _latest(db)
            if (row is None or (row['snapshot'], row['fingerprint']) != (snapshot_id, fingerprint)
                    or sequence is not None and row['sequence'] != sequence):
                return None
            material = json.loads(row['material'])
            if callable(eligible):
                eligible = eligible(material.get('policyVersion', policy.LEGACY))
            pool = material['candidatePool']
            state = json.loads(row['state'])
            if 'displayIds' not in state:
                self._choose_display(pool, state)
            by_id = {a['actionId']: a for a in pool}
            extra = {}
            if evidence_action in state['displayIds'] and evidence_action not in state['invalidated']:
                chart = by_id[evidence_action]['chart_id']
                if chart in eligible:
                    baseline = json.loads(row['baseline']).get(chart, {})
                    expected_revision = evidence_revision(material)
                    revision = material.get('evidenceRevision', expected_revision)
                    if revision != expected_revision:
                        raise ValueError('conflicting frozen evidence revision')
                    extra = dict(evidenceRevision=revision, record=baseline.get('record', {}) if baseline.get('state') == 'present' else {},
                                 modelVersions=material['modelVersions'])
            if 'displayPolicy' in material:
                extra['displayPolicy'] = material['displayPolicy']
            extra['displayLimits'] = state.get('displayLimits', {})
            return dict(**extra, batchId=row['id'], sourcePublicationId=row['snapshot'], sourceSequence=row['sequence'],
                        fingerprint=row['fingerprint'], generatedAt=material['generatedAt'],
                        catalogRevision=material['catalogRevision'], cohortRevision=material['cohortRevision'],
                        displayActions=[by_id[k] for k in state['displayIds']
                                        if by_id[k]['chart_id'] in eligible and k not in state['invalidated']])

    def makina_display(self, grant):
        """Read persisted owner assignments; only Makina sidecar receipts may be created."""
        from taiko_bot.makina.native import NativeGrant

        if not isinstance(grant, NativeGrant):
            raise PermissionError("missing native Makina grant")
        grant.verify(self.player_id)
        if not self.makina_root or not self.exists():
            return ()
        with self._transaction(read=True) as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name='batches' AND type='table'").fetchone():
                return ()
            row = db.execute("""
                SELECT id, snapshot, sequence, fingerprint,
                       json_extract(material,'$.catalogRevision') AS revision,
                       json_extract(state,'$.displayIds') AS ids,
                       (json_type(state,'$.assignedIds')='array'
                        AND json_type(state,'$.invalidated')='array'
                        AND NOT EXISTS (
                            SELECT 1 FROM json_each(state,'$.displayIds') AS shown
                            WHERE NOT EXISTS (SELECT 1 FROM json_each(state,'$.assignedIds') AS assigned
                                              WHERE assigned.value=shown.value)
                               OR EXISTS (SELECT 1 FROM json_each(state,'$.invalidated') AS removed
                                          WHERE removed.value=shown.value)
                        )) AS assigned
                FROM batches ORDER BY rowid DESC LIMIT 1
            """).fetchone()
            expected = (grant.publication_id, grant.sequence, grant.fingerprint)
            if (row is None or not row['assigned']
                    or not isinstance(row['revision'], str) or not row['revision']
                    or tuple(row[k] for k in ('snapshot', 'sequence', 'fingerprint')) != expected):
                return ()
            ids = json.loads(row['ids']) if row['ids'] is not None else None
            if (not isinstance(ids, list) or not all(isinstance(k, str) for k in ids)
                    or len(set(ids)) != len(ids)):
                return ()
            from .makina_display import assigned_cards
            from taiko_bot.makina.display_receipts import read_display, save_displays
            scope = dict(batchId=row['id'], publicationId=row['snapshot'], sequence=row['sequence'],
                         fingerprint=row['fingerprint'], catalogRevision=row['revision'])
            projected = assigned_cards(db, row['id'], ids)
            if len(projected) != len(ids):
                return ()
            grant.verify(self.player_id)
            save_displays(self.makina_root, self.player_id, scope, projected)
            cards = [read_display(self.makina_root, self.player_id, scope, key) for key in ids]
            if any(card != dict(original, **scope) for card, original in zip(cards, projected)):
                return ()
            actions = tuple(c for c in cards if c['chartId'] in grant.eligible)
        grant.verify(self.player_id)
        return actions

    def practice_fact_version(self, batch_id):
        # Read only while preparing an acknowledged-growth context, after the
        # native grant has validated the exact batch and all its assignments.
        with self._transaction(read=True) as db:
            row = db.execute("SELECT json_extract(material,'$.modelVersions.facts') "
                             "FROM batches WHERE id=?", (batch_id,)).fetchone()
        return row[0] if row else None

    def makina_action_status(self, grant, action):
        """Check original assignment even when the owner has since rotated or changed batches."""
        return self.makina_action_statuses(grant, [action])[digest(action)]

    def makina_action_statuses(self, grant, actions):
        """Validate original scope and immutable card content under a single native lease."""
        from taiko_bot.makina.native import NativeGrant
        from taiko_bot.makina.display_receipts import read_display

        if not isinstance(grant, NativeGrant):
            raise PermissionError("missing native Makina grant")
        grant.verify(self.player_id)
        unique = {digest(action): action for action in actions}
        statuses = dict.fromkeys(unique, 'missing')
        if not unique:
            return statuses
        try:
            mode = self.path.lstat().st_mode
        except FileNotFoundError:
            return statuses
        if not stat.S_ISREG(mode):
            raise ValueError('invalid player batch path')
        with self._transaction(read=True) as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name='batches' AND type='table'").fetchone():
                return statuses
            ids = json.dumps(sorted({action['batchId'] for action in unique.values()}))
            assignments = {}
            for row in db.execute("""
                SELECT id,snapshot,sequence,fingerprint,json_extract(material,'$.catalogRevision'),
                       json_extract(state,'$.assignedIds'),json_extract(state,'$.invalidated')
                FROM batches WHERE id IN (SELECT value FROM json_each(?))
                  AND json_type(state,'$.assignedIds')='array'
                  AND json_type(state,'$.invalidated')='array'
                  AND json_type(state,'$.displayIds')='array'
            """, (ids,)):
                assignments[tuple(row[:5])] = set(json.loads(row[5])), set(json.loads(row[6]))
            for key, action in unique.items():
                scope = tuple(action[name] for name in ('batchId','publicationId','sequence','fingerprint','catalogRevision'))
                assigned = assignments.get(scope)
                if assigned and action['actionId'] in assigned[0]:
                    original = read_display(self.makina_root, self.player_id, action, action['actionId'])
                    if original == action:
                        statuses[key] = 'revoked' if action['actionId'] in assigned[1] else 'available'
        grant.verify(self.player_id)
        return statuses

    def current_display(self, snapshot_id, fingerprint, eligible, *, sequence=None):
        """Collapsed Viewer projection for a caller with a verified visibility grant."""
        from .presentation import project_viewer

        batch = self._current_display_batch(snapshot_id, fingerprint, eligible, sequence=sequence)
        return project_viewer(batch) if batch is not None else None

    def held_receipt(self, *, growth=True):
        """The last confirmed whole Bot sheet, including its immutable growth context."""
        from .sheet_history import receipt
        if self.exists():
            with self._transaction(read=True) as db:
                return receipt(db, growth=growth)
        return None

    def held_sheet(self):
        from .sheet_history import held
        if self.exists():
            with self._transaction(read=True) as db:
                return held(db)
        return None

    def current_bot_display(self, snapshot_id, fingerprint, eligible):
        from .presentation import project_bot

        batch = self._current_display_batch(snapshot_id, fingerprint, eligible)
        return project_bot(batch) if batch is not None else None

    def growth_deliveries(self, after=0):
        """Only immutable, acknowledged full sheets can authorize practice creation."""
        if not self.exists():
            return []
        with self._transaction(read=True) as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name='bot_sheet_delivery'").fetchone():
                return []
            if 'growth' not in {r[1] for r in db.execute('PRAGMA table_info(bot_sheet_delivery)')}:
                return []
            return [dict(r) for r in db.execute('SELECT * FROM bot_sheet_delivery WHERE growth IS NOT NULL AND id>? ORDER BY id', (after,))]

    def legacy_delivery_time(self, action):
        """Historical exposure proof; assignment alone is never delivery."""
        if not self.exists():
            return None
        with self._transaction(read=True) as db:
            row = db.execute("SELECT json_extract(body,'$.timestamp') FROM events WHERE batch=? AND action=? "
                             "AND type='RecommendationDelivered' ORDER BY rowid LIMIT 1",
                             (action['batchId'], action['actionId'])).fetchone()
            return row[0] if row else None

    def deliver(self, batch_id, action_ids, *, timestamp=None, record_sheet=False, growth=None):
        """Record the delivered actions once per batch, including a late transport receipt."""
        timestamp = timestamp or _time()
        action_ids = tuple(dict.fromkeys(action_ids))
        with self._transaction() as db:
            row = _by_id(db, batch_id)
            state = json.loads(row['state'])
            ids = set(action_ids)
            if ids - set(state['assignedIds']):
                raise ValueError('delivery includes an unassigned action')
            baseline = json.loads(row['baseline'])
            latest = _latest(db)
            invalidated = set(state['invalidated'])
            delivered = {e['actionId'] for e in self._deliveries(db, batch_id)}
            pending = ids - delivered
            for a in json.loads(row['material'])['candidatePool']:
                if a['actionId'] not in pending:
                    continue
                payload = dict(baseline=baseline.get(a['chart_id']), sourcePublication=row['snapshot'])
                _record(db, self._event(batch_id, a, 'RecommendationDelivered', row['snapshot'], timestamp, payload))
                if latest['snapshot'] != row['snapshot'] or a['actionId'] in invalidated:
                    _record(db, self._event(batch_id, a, 'GoalSuperseded', latest['snapshot'], timestamp,
                                            dict(reason='expired_before_delivery', sourcePublication=latest['snapshot'])))
            if record_sheet:
                from .sheet_history import save
                save(db, batch_id, tuple(action_ids), timestamp, growth)

    def settlement(self, current, publication, eligible, *, verify):
        """Read the last successfully sent sheet; never rotate or record delivery."""
        verify()
        if not self.exists():
            return []
        from .sheet_history import summarize
        with self._transaction(read=True) as db:
            result = summarize(db, self.player_id, current, publication, _time(), eligible)
            verify()
        return result

    def detail(self, batch_id, action_id, *, provider, prepared, eligible):
        """Expand one visible card with the host's current recommendation read grant."""
        from taiko_application.private_input import thaw
        from .acceptance import digest

        provider.verify(prepared)
        publication = provider.recommendation_publication
        if (prepared.authorized_target.user_id != self.player_id or prepared.current_failure or
                not publication or prepared.provenance.current_view != digest(publication)):
            raise PermissionError('recommendation read grant does not match this view')
        detail = self._visible_detail(batch_id, action_id, publication['commitId'],
                                      digest(thaw(prepared.current)), eligible)
        provider.verify(prepared)
        return detail

    def viewer_detail(self, batch_id, action_id, *, grant, eligible, evidence=False):
        """Service-authenticated read; grants are issued only under a native read lease."""
        from .viewer_read import ViewerReadGrant

        if not isinstance(grant, ViewerReadGrant):
            raise PermissionError('missing Viewer read grant')
        grant.verify(self.player_id)
        detail = self._visible_detail(batch_id, action_id, grant.publication_id, grant.fingerprint,
                                      eligible, sequence=grant.sequence, evidence=evidence)
        grant.verify(self.player_id)
        return detail

    def _visible_detail(self, batch_id, action_id, publication_id, fingerprint, eligible, *, sequence=None, evidence=False):
        from .viewer_detail import project_detail, project_evidence_detail

        batch = self._current_display_batch(publication_id, fingerprint, eligible, sequence=sequence,
                                            evidence_action=action_id if evidence else None)
        if batch is not None and batch['batchId'] == batch_id:
            for action in batch['displayActions']:
                if action['actionId'] == action_id:
                    return project_evidence_detail(action, batch) if evidence else project_detail(action)
        raise KeyError('unknown visible batch action')

    def events(self, batch_id=None):
        if not self.exists():
            return []
        with self._transaction(read=True) as db:
            if batch_id is None:
                rows = db.execute('SELECT body FROM events ORDER BY rowid')
            else:
                rows = db.execute('SELECT body FROM events WHERE batch=? ORDER BY rowid', (batch_id,))
            return [json.loads(row[0]) for row in rows]
