"""Export confirmed pilot outcomes for a subsequent offline calibration, never raw scores."""
import argparse
from contextlib import closing
import hmac
import json
from pathlib import Path
import secrets
import sqlite3
import sys

from taiko_bot.recommendation_v3.contracts import SCHEMA, POLICY


def labels(path, cutoff, group_hash, catalog, fold):
    seen, result = set(), []
    secret = secrets.token_bytes(32)
    with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)) as db:
        rows = db.execute("""SELECT payload,issued,at,body FROM offers JOIN events USING(session,item)
             WHERE kind='RESULT' AND issued<at AND at<? ORDER BY issued DESC,session,item""", (cutoff,))
        for payload, issued, at, body in rows:
            item, outcome = json.loads(payload), json.loads(body)
            ev = item['evidence']
            if (ev['version'] != SCHEMA or ev['policy'] != POLICY or ev['catalog'] != catalog
                    or ev['models']['group'] != group_hash or ev['referenceFold'] != fold
                    or ev['asOf'] != issued or issued < ev['trainedBefore']):
                continue
            # Repeated previews preceding the same play do not create independent labels.
            key = item['subject'], item['family'], outcome['stageAfter']
            if key in seen:
                continue
            seen.add(key)
            uid = hmac.digest(secret, item['subject'].encode(), 'sha256').hex()
            result.append(dict(account=uid, mode=item['mode'], margin=item['prediction'] - item['target'],
                               at=at, hit=outcome['hit']))
    return dict(version='v3-input/1', source='wahlap', catalogHash=catalog, referenceFold=fold,
                cohortHash=group_hash, cutoff=cutoff, observations=result)


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('database', type=Path)
    cli.add_argument('cutoff', type=int)
    cli.add_argument('group_hash')
    cli.add_argument('catalog_hash')
    cli.add_argument('reference_fold', type=int, choices=[0, 1])
    args = cli.parse_args()
    json.dump(labels(args.database, args.cutoff, args.group_hash, args.catalog_hash, args.reference_fold),
              sys.stdout, allow_nan=False)
