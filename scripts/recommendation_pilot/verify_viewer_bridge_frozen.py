"""Verify a real, existing frozen 16-card batch through the HTTPS ASGI bridge, without copying scores."""
import argparse
from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.dont_write_bytecode = True
sys.path[:0] = [str(ROOT), str(ROOT/'packages/taiko-application/src')]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('state', 'userdata', 'songs'):
        parser.add_argument('--'+name, type=Path, required=True)
    parser.add_argument('--player', required=True)
    parser.add_argument('--r22-receipt', type=Path, help='Independent digest from capture_r22_contract.py')
    args = parser.parse_args()
    if not os.environ.get('QA_RUN_ID'):
        raise SystemExit('Use the existing memory QA wrapper.')
    from unittest.mock import patch
    from jsonschema import Draft202012Validator
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from taiko_bot.portfolio.batch import BatchStore
    from taiko_bot.portfolio.batch_selection import select_display
    from taiko_bot.portfolio.inputs import shelf
    from taiko_bot.portfolio.presentation import project_bot, project_viewer
    from taiko_bot.portfolio.viewer_detail import project_detail
    from taiko_bot.portfolio.viewer_contract import detail, snapshot
    from taiko_bot.portfolio.viewer_read import ViewerReader
    from taiko_bot.services.viewer_bridge import ACTION_V2, MOUNT, TOKEN_ENV, create_app
    from taiko_store.publication import PublicationStore

    source = PublicationStore(args.userdata, args.player, read_only=True, lock_timeout=2)
    store = BatchStore(args.state, args.player)
    def receipt():
        with source.shared():
            manifest = source.view()
            paths = [store.path, source.base/'committed.json', source.commits/(manifest['commitId']+'.json'),
                     source.objects/manifest['files']['current']['sha256']]
            return [sha256(p.read_bytes()).hexdigest() for p in paths]

    before = receipt()
    with sqlite3.connect(store.path.as_uri()+'?mode=ro', uri=True) as db:
        db.row_factory = sqlite3.Row
        row = db.execute('SELECT * FROM batches ORDER BY rowid DESC LIMIT 1').fetchone()
        material, state = json.loads(row['material']), json.loads(row['state'])
        event_count = db.execute('SELECT count(*) FROM events').fetchone()[0]
    eligible = shelf(args.songs)
    by_id = {a['actionId']: a for a in material['candidatePool']}
    ids = state.get('displayIds')
    if ids is None:
        ids = [a['actionId'] for a in select_display(material['candidatePool'], state)]
    actions = [by_id[k] for k in ids if k not in state['invalidated'] and by_id[k]['chart_id'] in eligible]
    assert len(actions) == 16 and Counter(a['module'] for a in actions) == dict.fromkeys(('pb', 'flag', 'specialist', 'crown'), 4)
    batch = dict(batchId=row['id'], sourcePublicationId=row['snapshot'], sourceSequence=row['sequence'],
                 fingerprint=row['fingerprint'], generatedAt=material['generatedAt'],
                 catalogRevision=material['catalogRevision'], cohortRevision=material['cohortRevision'],
                 displayActions=actions)
    token = 'isolated_viewer_bridge_QA_credential_0123456789'
    os.environ[TOKEN_ENV] = token
    app = FastAPI()
    app.mount(MOUNT, create_app(ViewerReader(args.state, args.userdata, args.songs)))
    with TestClient(app, base_url='https://center.example', headers={'Authorization': 'Bearer '+token}) as client:
        response = client.get(f'{MOUNT}/{args.player}/current')
        assert response.status_code == 200, (response.status_code, response.json())
        assert response.json() == snapshot(project_viewer(batch))
        actual_ids = [a['actionId'] for cards in response.json()['modules'].values() for a in cards]
        assert actual_ids == list(project_bot(batch).action_ids)
        schema = json.loads((ROOT/'docs/recommendation-r23/recommendation-portfolio-action-v2.schema.json').read_text())
        validate = Draft202012Validator(schema).validate
        details = []
        legacy = [response.json()]
        for action in actions:
            response = client.get(f"{MOUNT}/{args.player}/batches/{row['id']}/actions/{action['actionId']}")
            assert response.status_code == 200
            old = response.json()
            assert old == detail(row['id'], project_detail(action))
            legacy.append(old)
            response = client.get(response.request.url, headers={'Accept': ACTION_V2})
            assert response.status_code == 200
            new = response.json()
            validate(new)
            assert all(new[k] == v for k,v in old.items() if k != 'schemaVersion')
            assert new['sourcePublicationId'] == row['snapshot'] and new['fingerprint'] == row['fingerprint']
            assert new['evidenceRevision'] == dict(format=1,catalogRevision=batch['catalogRevision'],
                                                  cohortRevision=batch['cohortRevision'])
            details.append((response.request.url, new))
        with (patch('taiko_bot.portfolio.generator._cohort', side_effect=AssertionError('live cohort lookup')),
              patch.object(BatchStore, 'query', side_effect=AssertionError('regeneration')),
              patch.object(BatchStore, 'deliver', side_effect=AssertionError('delivery'))):
            for url, expected in details:
                assert client.get(url, headers={'Accept': ACTION_V2}).json() == expected
            assert client.get(f'{MOUNT}/{args.player}/current').json() == snapshot(project_viewer(batch))
    canonical = json.dumps(legacy, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()
    http_digest = sha256(canonical).hexdigest()
    if args.r22_receipt:
        assert http_digest == args.r22_receipt.read_text().strip(), 'original R2.2 HTTP responses differ'
    assert receipt() == before, 'Bridge changed archived batch or native Publication'
    with sqlite3.connect(store.path.as_uri()+'?mode=ro', uri=True) as db:
        assert db.execute('SELECT count(*) FROM events').fetchone()[0] == event_count
    report = dict(qa=os.environ['QA_RUN_ID'], sourceSequence=row['sequence'], realFrozenBatch=True,
                  originalR22HttpDigestMatched=bool(args.r22_receipt), legacyHttpSHA256=http_digest,
                  modules={m: sum(a['module'] == m for a in actions) for m in ('pb', 'flag', 'specialist', 'crown')},
                  v1AndV2DetailParity=16, frozenEvidenceRevisionMatches=16, liveCohortReadForbiddenReplay=16,
                  factStatusCounts={module: {key:dict(Counter(d['facts'][key]['status'] for _,d in details
                      if d['card']['module'] == module)) for key in next(d['facts'] for _,d in details
                      if d['card']['module'] == module)} for module in ('pb','flag','specialist','crown')},
                  snapshotExactMatch=16, detailAllowlistExactMatch=16, botOrderExactMatch=True,
                  batchBytesUnchanged=True, publicationBytesUnchanged=True, eventsAdded=0,
                  sourceBatchSHA256=before[0], candidatePoolNotRegenerated=True)
    (Path(os.environ['QA_EVIDENCE_DIR'])/'evidence-parity.json').write_text(
        json.dumps(report, ensure_ascii=False, indent=2)+'\n')
    print(json.dumps(report, ensure_ascii=False))


if __name__ == '__main__':
    main()
