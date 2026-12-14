"""Preserve legacy encrypted Hiroba records under a second, host-bound envelope."""
from hashlib import sha256
import hmac
import json
import subprocess

from ..db import transaction
from ..engine import Engine, fingerprint

TABLE = 'web_hiroba_credentials'
KEY = 'vault/hiroba'


def transform(action, name, data):
    args = ['/usr/bin/systemd-creds', action, '--name=' + name]
    if action == 'encrypt':
        args.append('--with-key=host')
    return subprocess.run([*args,'-','-'], input=data, capture_output=True, timeout=10, check=True).stdout


def seal(source, mark):
    source.execute('SELECT * FROM taiko.web_hiroba_credentials ORDER BY id')
    columns = [c[0] for c in source.description]
    if columns != ['id','taiko_no','email','password_enc','configured_by_qq','created_at','updated_at']:
        raise ValueError('Hiroba source drift')
    rows = list(source)
    checksum = sha256(repr(columns).encode()+b'\0'+b''.join(sorted(sha256(repr(r).encode()).digest() for r in rows)))
    if len(rows)!=mark['rows'] or checksum.hexdigest()!=mark['sha256']:
        raise ValueError('Hiroba snapshot changed')
    sealed = {}
    for row in rows:
        if not row[3] or row[1] in sealed:
            raise ValueError('Hiroba credential needs review')
        data = json.dumps(dict(zip(columns,row)),default=str,sort_keys=True,ensure_ascii=False).encode()
        ref = 'da2-hiroba-' + sha256(data).hexdigest()
        blob = transform('encrypt',ref,data)
        if not hmac.compare_digest(data, transform('decrypt',ref,blob)):
            raise ValueError('envelope verification failed')
        sealed[row[1]] = (row[4],ref,blob)
    return sealed


def readback(cur, run):
    cur.execute("""SELECT h.taiko_no,h.configured_by_qq,h.secret_ref,e.ciphertext
        FROM principal.web_hiroba_credentials h JOIN principal.hiroba_envelope e USING(run_id,secret_ref)
        WHERE h.run_id=%s AND e.partition_key=%s""",(run,KEY))
    return list(cur)


def store(conn, mark, sealed):
    engine = Engine(conn,'principal','viewer-vault',mark['sha256'],'systemd-host-v1',resume_input=True)
    run = engine.run
    with transaction(conn,'principal','loader') as cur:
        cur.execute("SELECT set_config('taiko.run_id',%s,true)", (run,))
        cur.execute("""SELECT expected_count,expected_hash,status FROM principal.partition
                    WHERE run_id=%s AND partition_key=%s FOR UPDATE""", (run,KEY))
        prior = cur.fetchone()
        if not prior:
            expected = fingerprint({TABLE: [(k,*v) for k,v in sealed.items()]})
            cur.execute("""INSERT INTO principal.partition(run_id,partition_key,expected_count,expected_hash,status)
                        VALUES(%s,%s,%s,%s,'loading')""", (run,KEY,*expected))
            for account,(owner,ref,blob) in sealed.items():
                cur.execute("INSERT INTO principal.hiroba_envelope VALUES (%s,%s,%s,%s)", (run,KEY,ref,blob))
                cur.execute("""INSERT INTO principal.web_hiroba_credentials(taiko_no,configured_by_qq,run_id,secret_ref)
                            VALUES (%s,%s,%s,%s)""", (account,owner,run,ref))
        else:
            if prior[2] != 'verified':
                raise ValueError('unverified credential input')
            expected = prior[:2]
        result = readback(cur,run)
        if (fingerprint({TABLE:result}) != expected or
                {r[0]:r[1:3] for r in result} != {k:v[:2] for k,v in sealed.items()}):
            raise ValueError('credential readback mismatch')
        if not prior:
            cur.execute("""UPDATE principal.partition SET status='verified',actual_hash=expected_hash,
                        imported_count=expected_count WHERE run_id=%s AND partition_key=%s""",(run,KEY))
