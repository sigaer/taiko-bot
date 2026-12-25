"""Independent bridge API tests: real ASGI, SQLite and native Publications; synthetic input only."""
from collections import Counter
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import replace
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator, FormatChecker, ValidationError

from taiko_bot.portfolio.acceptance import digest
from taiko_bot.portfolio.batch import BatchStore
from taiko_bot.portfolio.presentation import project_bot, project_viewer
from taiko_bot.portfolio.viewer_contract import detail, snapshot, wire
from taiko_bot.portfolio.viewer_detail import project_detail
from taiko_bot.portfolio.viewer_read import ViewerReader
from taiko_bot.services.viewer_bridge import MOUNT, TOKEN_ENV, create_app
from taiko_store.publication import PublicationError, PublicationStore
from viewer_bridge_fixtures import frozen_material

ROOT = Path(__file__).resolve().parents[2]
TOKEN = 'synthetic_viewer_bridge_secret_1234567890'
AUTH = {'Authorization': 'Bearer ' + TOKEN}


def tree_hash(root):
    return {str(p.relative_to(root)): sha256(p.read_bytes()).hexdigest()
            for p in root.rglob('*') if p.is_file()}


class ViewerBridgeTests(unittest.TestCase):
    def setUp(self):
        td = TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root = Path(td.name)
        self.env = patch.dict(os.environ, {TOKEN_ENV: TOKEN, 'TAIKO_RUNTIME_ENV_FILE': str(self.root/'absent')}, clear=True)
        self.env.start()
        self.addCleanup(self.env.stop)
        songs = self.root/'songs'
        songs.mkdir()
        catalog = [dict(id=i, shelf_status=0, level_4=9) for i in range(1, 53)]
        for name in ('song_data.json', 'song_data_raw.json'):
            (songs/name).write_text(json.dumps(catalog))
        self.native = PublicationStore(self.root/'userdata', '7')
        self.current = {'songs': [{'song_no': 1, 'level': 4, 'high_score': 900000}]}
        self.pub = self.publish(self.current)
        self.store = BatchStore(self.root/'batches', '7')
        self.batch = self.store.query(self.pub['commitId'], digest(self.current), self.current,
                                      frozen_material, sequence=self.pub['sequence'])
        self.reader = ViewerReader(self.root/'batches', self.native.root, songs)
        parent = FastAPI()
        parent.mount(MOUNT, create_app(self.reader))
        self.client = TestClient(parent, base_url='https://center.example', follow_redirects=False)
        self.addCleanup(self.client.close)
        self.path = MOUNT+'/7/current'

    def publish(self, current):
        with self.native.exclusive():
            self.native.adopt()
            self.native.commit({'current': json.dumps(current).encode()})
            return self.native.reader().publication

    def get(self, path=None, **kwargs):
        return self.client.get(path or self.path, headers=kwargs.pop('headers', AUTH), **kwargs)

    def action_path(self, action=None, batch=None, player='7'):
        action = action or self.batch['displayActions'][0]['actionId']
        return f"{MOUNT}/{player}/batches/{batch or self.batch['batchId']}/actions/{action}"

    def test_v2_stays_on_frozen_row_when_cohort_advances(self):
        from taiko_bot.services.viewer_bridge import ACTION_V2
        schema = json.loads((ROOT/'docs/recommendation-r23/recommendation-portfolio-action-v2.schema.json').read_text())
        validate = Draft202012Validator(schema).validate
        before = tree_hash(self.root)
        def read_details():
            values = []
            for action in self.batch['displayActions']:
                url = self.action_path(action['actionId'])
                old = self.get(url).json()
                response = self.get(url, headers={**AUTH,'Accept':ACTION_V2})
                self.assertEqual(response.status_code,200)
                new = response.json()
                validate(new)
                self.assertEqual({k:new[k] for k in old if k != 'schemaVersion'},
                                 {k:v for k,v in old.items() if k != 'schemaVersion'})
                values.append(new)
            return values
        with (patch('taiko_bot.portfolio.generator._cohort', return_value=('later',{})) as live,
              patch.object(BatchStore, 'deliver', side_effect=AssertionError('delivery')),
              patch.object(BatchStore, 'query', side_effect=AssertionError('new batch'))):
            first = read_details()
            live.return_value = ('newer',{'q50':99})
            self.assertEqual(first,read_details())
            live.assert_not_called()
        self.assertEqual(tree_hash(self.root),before)
        self.assertEqual(len(first),16)

    def test_v2_rejects_conflicting_persisted_evidence_revision(self):
        from taiko_bot.services.viewer_bridge import ACTION_V2
        with sqlite3.connect(self.store.path) as db:
            db.execute("UPDATE batches SET material=json_set(material,'$.evidenceRevision.cohortRevision','conflict')")
        response = self.get(self.action_path(),headers={**AUTH,'Accept':ACTION_V2})
        self.assertEqual(response.status_code,503)
        self.assertNotIn('facts',response.json())

    def test_snapshot_matches_all_sixteen_existing_projection_cards_and_is_read_only(self):
        before = tree_hash(self.root)
        with (patch.object(BatchStore, 'query', side_effect=AssertionError('write query')),
              patch.object(BatchStore, 'deliver', side_effect=AssertionError('delivery'))):
            first = self.get()
            second = self.get()
        self.assertEqual(first.status_code, 200)
        result = first.json()
        self.assertEqual(first.json(), second.json())
        expected = project_viewer(self.batch)
        self.assertEqual(result['modules'], {s.module: [wire(c) for c in s.cards] for s in expected.sections})
        self.assertEqual([c['actionId'] for cards in result['modules'].values() for c in cards],
                         list(project_bot(self.batch).action_ids))
        self.assertEqual(Counter({m: len(a) for m, a in result['modules'].items()}),
                         {'pb': 4, 'flag': 4, 'specialist': 4, 'crown': 4})
        self.assertEqual(result['sourcePublicationId'], self.pub['commitId'])
        self.assertEqual(result['sourceSequence'], self.pub['sequence'])
        self.assertEqual(result['fingerprint'], digest(self.current))
        self.assertEqual(result['generatedAt'], self.batch['generatedAt'])
        self.assertEqual(result['catalogRevision'], self.batch['catalogRevision'])
        self.assertEqual(result['cohortRevision'], self.batch['cohortRevision'])
        self.assertEqual(tree_hash(self.root), before)
        self.assertEqual(first.headers['cache-control'], 'private, no-store')
        for key in ('candidatePool', 'activeActions', 'playerId', 'reason', 'evidence', 'PRIVATE', '/private'):
            self.assertNotIn(key, first.text)
        self.validate(result, 'recommendation-portfolio-snapshot-v1.schema.json')

    def test_high_speed_processing_details_do_not_mislabel_the_public_goal(self):
        from taiko_bot.services.viewer_bridge import ACTION_V2
        action = next(a for a in self.batch['displayActions'] if a['module'] == 'specialist')
        with sqlite3.connect(self.store.path) as db:
            material = json.loads(db.execute('SELECT material FROM batches WHERE id=?', (self.batch['batchId'],)).fetchone()[0])
            frozen = next(a for a in material['candidatePool'] if a['actionId'] == action['actionId'])
            frozen['kind'] = 'train_high_speed_processing'
            frozen['evidence']['details']['dimension'] = 'speed'
            db.execute('UPDATE batches SET material=? WHERE id=?', (json.dumps(material), self.batch['batchId']))
        before = tree_hash(self.root)
        for accept in ('application/json', ACTION_V2):
            response = self.get(self.action_path(action['actionId']), headers={**AUTH, 'Accept': accept})
            self.assertEqual(response.status_code, 200)
            result = response.json()
            self.assertEqual(result['card']['kind'], 'train_high_speed_processing')
            self.assertNotIn('dimension', result['evidenceDetails'])
        self.assertEqual(tree_hash(self.root), before)

    def test_acknowledged_sheet_survives_a_later_unsent_rotation_and_exposes_exactly_its_details(self):
        from taiko_bot.portfolio.sheet_history import save
        material = frozen_material()
        limits = dict(pb=6, flag=6, specialist=2, crown=2)
        chosen = {module: [a['actionId'] for a in material['candidatePool'] if a['module'] == module]
                  [start:start + limits[module]][::-1] for start, module in zip((0, 6, 12, 14), limits)}
        with sqlite3.connect(self.store.path) as db:
            save(db, self.batch['batchId'], sum(chosen.values(), []), '2026-12-10T10:00:00Z')
            # A failed delivery can leave a different display budget on the same batch.
            state = json.loads(db.execute('SELECT state FROM batches').fetchone()[0])
            state['displayLimits'] = dict(pb=2, flag=2, specialist=6, crown=6)
            db.execute('UPDATE batches SET state=?', (json.dumps(state),))
        original = BatchStore._transaction

        @contextmanager
        def read_receipt(store, *, read):
            self.assertTrue(read)
            with original(store, read=True) as db:
                yield SimpleNamespace(postgres=True, execute=db.execute)

        before = tree_hash(self.root)
        with patch.object(BatchStore, '_transaction', read_receipt), patch('taiko_bot.portfolio.publication_state.head', return_value=None):
            response = self.get()
            self.assertEqual(response.status_code, 200)
            self.assertEqual({k: [card['actionId'] for card in cards]
                              for k, cards in response.json()['modules'].items()}, chosen)
            for action in chosen['pb'][4:] + chosen['flag'][4:]:
                self.assertEqual(self.get(self.action_path(action)).json()['card']['actionId'], action)
            hidden = next(a for a in material['candidatePool'] if a['module']=='pb' and a['actionId'] not in chosen['pb'])
            self.assertEqual(self.get(self.action_path(hidden['actionId'])).status_code, 404)
        self.assertEqual(tree_hash(self.root), before)

    def test_legacy_selection_without_receipt_only_exposes_the_bot_default_sheet(self):
        material = frozen_material()
        shown = [a for group, module in enumerate(('pb', 'flag', 'specialist', 'crown'))
                 for a in [a for a in material['candidatePool'] if a['module'] == module][group * 6:group * 6 + 6]]
        with sqlite3.connect(self.store.path) as db:
            state = json.loads(db.execute('SELECT state FROM batches WHERE id=?', (self.batch['batchId'],)).fetchone()[0])
            state['displayIds'] = [a['actionId'] for a in shown]
            state['assignedIds'] = sorted(set(state['assignedIds']) | set(state['displayIds']))
            db.execute('UPDATE batches SET state=? WHERE id=?', (json.dumps(state), self.batch['batchId']))
        before = tree_hash(self.root)
        response = self.get()
        self.assertEqual(response.status_code, 200)
        schema = json.loads((ROOT/'docs/recommendation-r22/viewer-bridge/recommendation-portfolio-snapshot-v1.schema.json').read_text())
        Draft202012Validator(schema, format_checker=FormatChecker()).validate(response.json())
        for module, cards in response.json()['modules'].items():
            group = [a for a in shown if a['module'] == module]
            self.assertEqual([c['actionId'] for c in cards], [a['actionId'] for a in group[:4]])
            self.assertEqual(self.get(self.action_path(group[0]['actionId'])).status_code, 200)
            for extra in group[4:]:
                self.assertEqual(self.get(self.action_path(extra['actionId'])).status_code, 404)
        self.assertEqual(tree_hash(self.root), before)

    def test_details_for_all_visible_actions_use_existing_allowlist_without_writes(self):
        before = tree_hash(self.root)
        with patch.object(BatchStore, 'deliver', side_effect=AssertionError('delivery')):
            for action in self.batch['displayActions']:
                response = self.get(self.action_path(action['actionId']))
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json(), detail(self.batch['batchId'], project_detail(action)))
                self.validate(response.json(), 'recommendation-portfolio-action-v1.schema.json')
                for key in ('PRIVATE', '/private', 'candidatePool', 'activeActions', 'otherPlayer', 'raw'):
                    self.assertNotIn(key, response.text)
        self.assertEqual(tree_hash(self.root), before)

    def test_missing_bad_developer_and_duplicate_credentials_are_denied_before_io(self):
        os.environ['TAIKO_VIEWER_DEVELOPER_TOKEN'] = 'developer_credential_123456789012345'
        with patch.object(self.reader, 'read', side_effect=AssertionError('unauthorized IO')):
            for auth in ({}, {'Authorization': 'Basic '+TOKEN}, {'Authorization': 'Bearer wrong'},
                         {'Authorization': 'Bearer '+os.environ['TAIKO_VIEWER_DEVELOPER_TOKEN']},
                         [('Authorization', 'Bearer '+TOKEN), ('Authorization', 'Bearer '+TOKEN)]):
                response = self.get(headers=auth)
                self.assertEqual(response.status_code, 401)
                self.assertEqual(response.json()['error']['code'], 'UNAUTHORIZED')
                self.assertIn('WWW-Authenticate', response.headers)

    def test_https_is_required_and_arbitrary_forwarding_header_is_ignored(self):
        response = self.get('http://center.example'+self.path,
                            headers={**AUTH, 'X-Forwarded-Proto': 'https'})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()['error']['code'], 'HTTPS_REQUIRED')

    def test_missing_or_reused_configuration_fails_closed(self):
        for token in ('', 'short', 'bad token '*8, TOKEN):
            os.environ[TOKEN_ENV] = token
            os.environ['TAIKO_VIEWER_DEVELOPER_TOKEN'] = TOKEN
            self.assertEqual(self.get().status_code, 503)

    def test_server_credential_revocation_is_rechecked_before_return(self):
        original = self.store.current_display
        def revoke(*args, **kwargs):
            value = original(*args, **kwargs)
            os.environ[TOKEN_ENV] = 'revoked_new_credential_1234567890123456'
            return value
        with patch.object(BatchStore, 'current_display', side_effect=revoke):
            self.assertEqual(self.get().status_code, 401)

    def test_current_publication_advance_returns_explicit_conflict_for_both_routes(self):
        self.publish({'songs': [{'song_no': 1, 'level': 4, 'high_score': 920000}]})
        before = tree_hash(self.root)
        for path in (self.path, self.action_path()):
            response = self.get(path)
            self.assertEqual(response.status_code, 409)
            self.assertEqual(response.json()['error']['code'], 'PUBLICATION_MISMATCH')
        self.assertEqual(tree_hash(self.root), before)

    def test_fingerprint_and_sequence_conflicts_never_fall_back_to_old_batch(self):
        for column, value in (('fingerprint', 'wrong'), ('sequence', 999)):
            with self.subTest(column=column):
                with sqlite3.connect(self.store.path) as db:
                    db.execute(f'UPDATE batches SET {column}=?', (value,))
                self.assertEqual(self.get().status_code, 409)
                with sqlite3.connect(self.store.path) as db:
                    db.execute('UPDATE batches SET fingerprint=?,sequence=?', (digest(self.current), self.pub['sequence']))

    def test_no_batch_or_publication_does_not_create_storage(self):
        for player, code in (('unknown', 'PUBLICATION_NOT_FOUND'), ('8', 'BATCH_NOT_FOUND')):
            if player == '8':
                native = PublicationStore(self.native.root, player)
                with native.exclusive():
                    native.adopt()
                    native.commit({'current': b'{"songs":[]}'})
            before = tree_hash(self.root)
            response = self.get(MOUNT+'/'+player+'/current')
            self.assertEqual(response.status_code, 404)
            self.assertEqual(response.json()['error']['code'], code)
            self.assertEqual(tree_hash(self.root), before)

    def test_wrong_player_batch_hidden_or_rotated_out_action_is_denied(self):
        hidden = next(a for a in self.batch['candidatePool'] if a not in self.batch['displayActions'])
        for path in (self.action_path(hidden['actionId']), self.action_path(batch='0'*32),
                     self.action_path(player='8'), self.action_path('0'*64)):
            self.assertEqual(self.get(path).status_code, 404)
        old = self.batch['displayActions'][0]['actionId']
        self.store.query(self.pub['commitId'], digest(self.current), self.current,
                         lambda: None, operation='rotate', sequence=self.pub['sequence'])
        self.assertEqual(self.get(self.action_path(old)).status_code, 404)

    def test_delisted_and_invalidated_actions_are_not_visible(self):
        action = self.batch['displayActions'][0]
        with patch('taiko_bot.portfolio.viewer_read.shelf', return_value=set()):
            self.assertEqual(self.get(self.action_path(action['actionId'])).status_code, 404)
            self.assertTrue(all(not cards for cards in self.get().json()['modules'].values()))
        state = deepcopy(self.batch['rotationState'])
        state['invalidated'].append(action['actionId'])
        with sqlite3.connect(self.store.path) as db:
            db.execute('UPDATE batches SET state=?', (json.dumps(state),))
        self.assertEqual(self.get(self.action_path(action['actionId'])).status_code, 404)

    def test_legacy_batch_display_upgrade_remains_in_memory_only(self):
        state = deepcopy(self.batch['rotationState'])
        del state['displayIds']
        with sqlite3.connect(self.store.path) as db:
            db.execute('UPDATE batches SET state=?', (json.dumps(state),))
        before = tree_hash(self.root)
        self.assertEqual(self.get().status_code, 200)
        self.assertEqual(tree_hash(self.root), before)

    def test_pending_recovery_and_corrupt_publication_fail_without_repair(self):
        pending = self.native.base/'pending.json'
        pending.write_text('{}')
        before = tree_hash(self.root)
        self.assertEqual(self.get().status_code, 503)
        self.assertEqual(tree_hash(self.root), before)
        pending.unlink()
        with self.native.shared():
            object_path = self.native.objects/self.native.view()['files']['current']['sha256']
        object_path.write_bytes(b'bad data')
        before = tree_hash(self.root)
        response = self.get()
        self.assertEqual(response.status_code, 503)
        self.assertNotIn(str(self.root), response.text)
        self.assertEqual(tree_hash(self.root), before)

    def test_readonly_store_never_creates_missing_lock_or_root_and_rejects_writes(self):
        missing = self.root/'missing'
        with self.assertRaises(FileNotFoundError):
            PublicationStore(missing, '7', read_only=True)
        self.assertFalse(missing.exists())
        source = PublicationStore(self.native.root, '7', read_only=True)
        with self.assertRaises(PublicationError):
            with source.exclusive():
                pass
        (self.native.base/'lock').unlink()
        before = tree_hash(self.root)
        self.assertEqual(self.get().status_code, 404)
        self.assertEqual(tree_hash(self.root), before)

    def test_grant_rejects_cross_identity_tampering_and_expired_lease(self):
        with self.reader.grant('7', lambda: None) as grant:
            for bad in (replace(grant, player_id='8'), replace(grant, publication_id='0'*32),
                        replace(grant, fingerprint='0'*64), replace(grant, sequence=999),
                        replace(grant, _issuer=object())):
                with self.assertRaises(PermissionError):
                    self.store.viewer_detail(self.batch['batchId'], self.batch['displayActions'][0]['actionId'],
                                              grant=bad, eligible=set())
        with self.assertRaises(PublicationError):
            grant.verify('7')

    def test_invalid_path_id_and_unsupported_methods(self):
        for path in (MOUNT+'/'+'a'*129+'/current', self.action_path(batch='invalid'), self.action_path('invalid')):
            self.assertEqual(self.get(path).status_code, 400)
        for method in ('post', 'put', 'delete'):
            self.assertEqual(getattr(self.client, method)(self.path, headers=AUTH).status_code, 405)

    def test_schemas_and_sanitized_examples_are_complete_and_reject_extra_private_fields(self):
        base = ROOT/'docs/recommendation-r22/viewer-bridge'
        for kind, schema_name in (('snapshot', 'snapshot'), ('action', 'action')):
            schema = json.loads((base/f'recommendation-portfolio-{schema_name}-v1.schema.json').read_text())
            Draft202012Validator.check_schema(schema)
            example = json.loads((base/f'{kind}.example.json').read_text())
            validator = Draft202012Validator(schema, format_checker=FormatChecker())
            validator.validate(example)
            bad = deepcopy(example)
            bad['candidatePool'] = []
            with self.assertRaises(ValidationError):
                validator.validate(bad)
            if kind == 'snapshot':
                self.assertEqual({m: len(a) for m, a in example['modules'].items()},
                                 dict.fromkeys(('pb', 'flag', 'specialist', 'crown'), 4))
                self.assertEqual(len({a['actionId'] for rows in example['modules'].values() for a in rows}), 16)
            else:
                bad = deepcopy(example)
                bad['evidenceDetails']['otherPlayer'] = '8'
                with self.assertRaises(ValidationError):
                    validator.validate(bad)

    def test_missing_catalog_is_storage_unavailable_without_claiming_publication_absence(self):
        (self.root/'songs/song_data_raw.json').unlink()
        response = self.get()
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()['error']['code'], 'READ_UNAVAILABLE')

    @staticmethod
    def validate(value, filename):
        schema = json.loads((ROOT/'docs/recommendation-r22/viewer-bridge'/filename).read_text())
        Draft202012Validator(schema, format_checker=FormatChecker()).validate(value)

    def test_bridge_is_only_mounted_on_dedicated_center_listener(self):
        from taiko_bot.bootstrap import create_app as bootstrap
        for profile in ('center', 'client'):
            app = FastAPI()
            nonebot = SimpleNamespace(init=Mock(), get_driver=Mock(return_value=Mock()),
                                      load_plugin=Mock(return_value=object()), get_asgi=lambda: app,
                                      logger=Mock())
            modules = {'nonebot': nonebot, 'taiko_bot.runtime.qq_adapter': SimpleNamespace(Adapter=object),
                       'onebot_runtime.adapter': SimpleNamespace(Adapter=object),
                       'sakura_command_routing': SimpleNamespace(install=Mock()),
                       'taiko_bot.runtime.package_inventory': SimpleNamespace(runtime_inventory=lambda: {}),
                       'taiko_bot.runtime.player.center.runtime_env': SimpleNamespace(load_runtime_environment=Mock()),
                       'taiko_bot.local_api': SimpleNamespace(app=FastAPI())}
            with patch.dict(sys.modules, modules), patch.dict(os.environ, {'TAIKO_SONG_PROFILE': profile}):
                self.assertIs(bootstrap(), app)
            with TestClient(app, base_url='https://center.example') as client:
                response = client.get(self.path, headers=AUTH)
                self.assertEqual(response.status_code, 404)

        from taiko_bot.services.viewer_bridge import create_center_app
        with TestClient(create_center_app(), base_url='https://127.0.0.1') as client:
            self.assertEqual(client.get(self.path).status_code, 401)


if __name__ == '__main__':
    unittest.main()
