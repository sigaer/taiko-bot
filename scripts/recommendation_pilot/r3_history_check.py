"""Verify the Gate 1 byte digest without replaying recommendations or exporting rows."""
import argparse
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from zoneinfo import ZoneInfo


def verify(root, reference):
    audit=json.loads(reference.read_bytes())
    cutoff=datetime.fromisoformat(audit['cutoff'])
    marks=[]
    def within(value):
        date=datetime.fromisoformat(value)
        return (date if date.tzinfo else date.replace(tzinfo=ZoneInfo('Asia/Shanghai')))<=cutoff
    def add(value):
        marks.append(sha256(value.encode()).hexdigest())
    for p in root.glob('player-*.sqlite3'):
        with sqlite3.connect(p.resolve().as_uri()+'?mode=ro',uri=True) as db:
            db.execute('pragma query_only=on')
            db.execute('begin')
            if not db.execute("select 1 from sqlite_master where type='table' and name='batches'").fetchone():
                continue
            sheets=db.execute("select 1 from sqlite_master where name='bot_sheet_delivery'").fetchone()
            for bid,snap,fp,mat,baseline in db.execute('select id,snapshot,fingerprint,material,baseline from batches'):
                if not within(json.loads(mat)['generatedAt']):
                    continue
                add(snap+fp+mat+baseline)
                for body, in db.execute('select body from events where batch=?',(bid,)):
                    if within(json.loads(body)['timestamp']):
                        add(body)
                if sheets:
                    for ids,at in db.execute('select actions,at from bot_sheet_delivery where batch=?',(bid,)):
                        if within(at):
                            add(bid+ids+at)
    result=sha256(''.join(sorted(marks)).encode()).hexdigest()
    if result!=audit['evidenceHash']:
        raise ValueError('historical digest differs')
    print('Verified historical batches, baselines, events and sheet acknowledgements:',result)


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('batches',type=Path)
    cli.add_argument('audit',type=Path)
    args=cli.parse_args()
    verify(args.batches,args.audit)
