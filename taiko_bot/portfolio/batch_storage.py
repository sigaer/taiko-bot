"""SQLite row and payload helpers shared by observation, preparation and selection."""
import json

from .contracts import QUOTAS

METADATA = ('catalogRevision', 'cohortRevision', 'coreVersion', 'modelVersions', 'scoringAssumption')


def _json(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


def _latest(db):
    return db.execute('SELECT * FROM batches ORDER BY rowid DESC LIMIT 1').fetchone()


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
