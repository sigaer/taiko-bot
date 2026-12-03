"""Validate exactly the reviewed bytes before using any statistical evidence."""
from base64 import b64decode
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
import re
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from jsonschema import Draft202012Validator, FormatChecker

ROOT=Path(__file__).resolve().parents[2]
DOC=ROOT/'docs/recommendation-r25'
PROTOCOL=json.loads((DOC/'protocol.json').read_text())
POLICY_HASH=sha256((DOC/'protocol.json').read_bytes()).hexdigest()
SCHEMA=Draft202012Validator(json.loads((DOC/'artifact-v1.schema.json').read_text()),format_checker=FormatChecker())

def canonical(data):
    return json.dumps(data,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()

def digest(data):
    return sha256(canonical(data)).hexdigest()

def bounded(path,limit):
    with path.open('rb') as f: data=f.read(limit+1)
    if len(data)>limit: raise ValueError('oversize file')
    return data

def decode(raw):
    def pairs(items):
        result=dict(items)
        if len(result)!=len(items): raise ValueError('duplicate JSON key')
        return result
    return json.loads(raw,object_pairs_hook=pairs)

def check(test,message):
    if not test: raise ValueError(message)

def validate(data,source,partition,plan):
    SCHEMA.validate(data)
    check(data['provenance']['protocolSHA256']==POLICY_HASH and data['provenance']['source']==source,'protocol/source mismatch')
    check((data['partition'],data['planDigest'])==(partition,plan) and (partition=='train')==(plan is None),'split/plan mismatch')
    dates=[datetime.fromisoformat(s.replace('Z','+00:00')) for s in (data['observationWindow']['start'],data['observationWindow']['end'],data['generatedAt'])]
    check(dates[0]<dates[1]<=dates[2],'observation window mismatch')
    seen=set()
    for g in data['groups']:
        key=(g['module'],g['ratingBand'])
        check(key not in seen,'duplicate group'); seen.add(key)
        n=g['sampleCount']; cells=g['cells']
        check(10<=g['independentChartCount']<=n==g['independentAccountCount']==sum(c['count'] for c in cells),'sample mismatch')
        check(g['validObservationCount']==sum(c['count'] for c in cells if c['valid'])==n-g['missingCount'],'coverage mismatch')
        signatures=set()
        for c in cells:
            signature=digest({k:v for k,v in c.items() if k!='count'})
            check(signature not in signatures,'duplicate joint cell'); signatures.add(signature)
            check(not c['reasons'] or c['feedback'] in ('ADJUST','REJECT'),'invalid reason')
            check(c['attempt']=='TRIED' or c['afterAttempt'] is None,'invalid time match')
            check(c['valid'] or c['reached'] is None,'missing observation counted')
            check(c['valid']==(c['diagnostic'] is None),'invalid diagnostic')
            if g['module']=='pb':
                check((c['valid'] and c['afterAttempt'] is True) or all(c[k] is None for k in ('stable','challenge')),'unobserved error')
            if g['module']=='specialist':
                check(c['reached'] is None and (c['completed'] is None or c['attempt']=='TRIED'),'invalid training observation')
    check(sum(g['sampleCount'] for g in data['groups'])<=50000,'study size exceeds bound')

def read_reviewed(path,receipt_path,key_path,source,partition,plan=None):
    raw=bounded(path,16<<20)
    receipt=decode(bounded(receipt_path,2048))
    check(set(receipt)=={'schemaVersion','artifactSHA256','reviewerKeySHA256','approvedAt','signature'} and receipt['schemaVersion']==1,'invalid receipt')
    sha=sha256(raw).hexdigest()
    check(receipt['artifactSHA256']==sha,'artifact digest mismatch')
    key=serialization.load_pem_public_key(bounded(key_path,4096))
    check(isinstance(key,Ed25519PublicKey),'expected trusted Ed25519 key')
    key_id=sha256(key.public_bytes(serialization.Encoding.DER,serialization.PublicFormat.SubjectPublicKeyInfo)).hexdigest()
    check(key_id==receipt['reviewerKeySHA256'],'untrusted reviewer')
    key.verify(b64decode(receipt['signature'],validate=True),raw)
    data=decode(raw)
    validate(data,source,partition,plan)
    return data,sha
