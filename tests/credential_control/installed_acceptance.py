"""Installed-wheel credential control acceptance; run only under memory wrapper with -I."""
import base64
from concurrent.futures import ThreadPoolExecutor
import hashlib
import hmac
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import shutil
import sys
import tempfile
import threading
import time
import types
import unittest

import argparse
import importlib
import importlib.metadata
import io
import subprocess
import sysconfig

parser=argparse.ArgumentParser()
parser.add_argument('--output',type=Path,required=True)
parser.add_argument('--expected-version',default='0.14.2')
args=parser.parse_args()
if not args.output.is_absolute() or args.output.exists():
    raise SystemExit('Evidence output must be a new absolute path')
if not sys.flags.isolated:
    raise SystemExit('Must launch with Python -I')
workspace=Path(tempfile.mkdtemp(prefix='taiko-installed-control-',dir='/var/tmp'))
os.chdir(workspace)
for key in list(os.environ):
    if key.startswith(('TAIKO_', 'PYTHONPATH', 'PYTHONHOME', 'PYTHON_MEMORY_RUNTIME_ROOT')) or key.upper().endswith('_PROXY'):
        os.environ.pop(key,None)
for key in ('TAIKO_BOT_ROOT','TAIKO_RUNTIME_ROOT','TAIKO_CENTER_ROOT'):
    os.environ[key]=str(workspace)
os.environ['MPLCONFIGDIR']=str(workspace/'mpl')
os.environ['TMPDIR']=str(workspace)
def guard(event, values):
    if event == 'socket.connect':
        address=values[1]
        if not isinstance(address,tuple) or address[0] not in ('127.0.0.1','::1'):
            raise RuntimeError('Non-loopback network access forbidden')
    if event == 'open' and isinstance(values[0],(str,bytes)):
        path=os.fsdecode(values[0])
        if any(path == root or path.startswith(root+'/') for root in ('/home/sigaer/taiko','/home/sigaer/git','/home/sigaer/sekai','/www/wwwroot')):
            raise RuntimeError('Production tree access forbidden')
sys.addaudithook(guard)
# Unrelated public-score functionality must not import upstream/SQL integrations.
stub=types.ModuleType('taiko_bot.runtime.player.center.public_score_token')
stub.PublicScoreTokenError=RuntimeError
stub.fetch_latest_userdata_by_token=lambda *a,**k:(_ for _ in ()).throw(AssertionError('public-score excluded'))
sys.modules[stub.__name__]=stub
control=importlib.import_module('taiko_bot.services.credential_control')
client=importlib.import_module('taiko_bot.cli.credential_control')
service=importlib.import_module('taiko_bot.services.public_api')
signed_upload=client.signed_upload
real_writer=service.update_cookie
purelib=Path(sysconfig.get_path('purelib')).resolve()
version=importlib.metadata.version('taiko-bot')
if version != args.expected_version:
    raise SystemExit('Unexpected installed distribution version')
proof=[]
for module in (control,client,service):
    path=Path(module.__file__).resolve()
    if not path.is_relative_to(purelib):
        raise SystemExit('Module is outside current interpreter site-packages')
    proof.append(dict(module=module.__name__,path=str(path),sha256=hashlib.sha256(path.read_bytes()).hexdigest()))


def encode(value):
    return base64.urlsafe_b64encode(json.dumps(value, separators=(',', ':')).encode()).decode().rstrip('=')


def upstream(owner=293, expiry=None):
    # Credential payload is opaque to caller auth; this is not a real login.
    return encode({'alg': 'HS256', 'typ': 'JWT'}) + '.' + encode({'id': owner, 'exp': int(time.time()) + 600 if expiry is None else expiry}) + '.c3ludGhldGlj'


def change_signed(header, secret, **claims):
    parts = header[7:].split('.')
    body = json.loads(control._decode(parts[1]));body.update(claims)
    unsigned = parts[0] + '.' + encode(body)
    return 'Bearer ' + unsigned + '.' + base64.urlsafe_b64encode(hmac.digest(bytes.fromhex(secret), unsigned.encode(), 'sha256')).decode().rstrip('=')


class ControlCase(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix='credential-control-test-', dir='/var/tmp'))
        self.config = self.root / 'control.json'
        self.secret = secrets.token_hex(32)
        self.policy = {'schema': 1, 'ownerId': '293', 'clients': {'synthetic-operator': {
            'keyHex': self.secret, 'status': 'active', 'expiresAt': int(time.time()) + 3600,
            'owners': ['293'], 'audiences': ['taiko-token', 'miku-taiko-login'], 'scopes': [control.SCOPE]}}}
        self.save()
        self.previous = os.environ.get('TAIKO_CREDENTIAL_CONTROL_CONFIG')
        os.environ['TAIKO_CREDENTIAL_CONTROL_CONFIG'] = str(self.config)
        self.received = []
        self.servers = []
        self.current = threading.local()
        self.modules = {}

    def save(self):
        self.config.write_text(json.dumps(self.policy));self.config.chmod(0o600)

    def tearDown(self):
        for server, thread in self.servers:
            server.shutdown();server.server_close();thread.join(3)
            self.assertFalse(thread.is_alive())
        if self.previous is None:os.environ.pop('TAIKO_CREDENTIAL_CONTROL_CONFIG', None)
        else:os.environ['TAIKO_CREDENTIAL_CONTROL_CONFIG'] = self.previous
        shutil.rmtree(self.root)

    def start(self, audience):
        owner = self
        module=service
        module.CONFIG_PATH=self.root/'synthetic-app.json'
        self.modules[audience]=(module,real_writer)
        module.update_cookie=owner.received.append
        class Handler(module.SongDataHandler):
            def log_message(self,*args):pass
        path='/api/token'
        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        server.daemon_threads = True
        thread = threading.Thread(target=server.serve_forever);thread.start()
        self.servers.append((server, thread))
        return server.server_port, path

    def ask(self, endpoint, body, authorization=None):
        connection = HTTPConnection('127.0.0.1', endpoint[0], timeout=3)
        try:
            headers = {'Content-Type': 'application/json'}
            if authorization is not None:headers['Authorization'] = authorization
            connection.request('POST', endpoint[1], body, headers)
            response = connection.getresponse();raw = response.read(4097)
            self.assertLess(len(raw), 4097)
            self.assertIn('no-store', response.getheader('Cache-Control', ''))
            self.assertNotIn(upstream().encode(), raw)
            self.assertNotIn(self.secret.encode(), raw)
            return response.status
        finally:connection.close()

    def signed(self, audience, credential=None):
        return signed_upload(dict(clientId='synthetic-operator', keyHex=self.secret, ownerId='293', audience=audience), credential or upstream())

    def test_both_anonymous_original_probe_requests_denied_no_writer_or_ledger(self):
        for audience in ('taiko-token',):
            endpoint = self.start(audience)
            old_encode=lambda value:base64.urlsafe_b64encode(json.dumps(value).encode()).decode().rstrip('=')
            original_token='synthetic-not-an-upstream-credential' if audience=='taiko-token' else old_encode({'alg':'HS256','typ':'JWT'})+'.'+old_encode({'id':1,'exp':1})+'.c3ludGhldGlj'
            self.assertEqual(self.ask(endpoint, json.dumps({'token':original_token}).encode()),401)
        self.assertEqual(self.received, [])
        self.assertFalse((self.root/'credential-nonces.sqlite3').exists())

    def test_both_valid_signed_consumer_exactly_one_write_then_replay_denied(self):
        for audience in ('taiko-token',):
            endpoint = self.start(audience);body, authorization = self.signed(audience)
            before = len(self.received)
            self.assertEqual(self.ask(endpoint, body, authorization), 200)
            self.assertEqual(len(self.received), before+1)
            self.assertEqual(self.ask(endpoint, body, authorization), 409)
            self.assertEqual(len(self.received), before+1)

    def test_both_negative_authorization_matrix_no_writer(self):
        for audience in ('taiko-token',):
            endpoint = self.start(audience);body, authorization = self.signed(audience);now=int(time.time())
            cases = [
                ('developer token', 'Bearer ordinary-developer-key-12345678901234567890', body, 401),
                ('wrong signature', authorization[:-8] + 'AAAAAAAA', body, 401),
                ('wrong issuer', change_signed(authorization,self.secret,iss='other'), body, 401),
                ('wrong audience', change_signed(authorization,self.secret,aud='other'), body, 403),
                ('wrong subject', change_signed(authorization,self.secret,sub='another-client'), body, 401),
                ('wrong scope', change_signed(authorization,self.secret,scope='source_read'), body, 403),
                ('wrong owner', change_signed(authorization,self.secret,ownerId='294'), body, 403),
                ('expired', change_signed(authorization,self.secret,iat=now-61,nbf=now-61,exp=now-1), body, 401),
                ('not yet valid', change_signed(authorization,self.secret,nbf=now+20), body, 401),
                ('overlong ttl', change_signed(authorization,self.secret,exp=now+600), body, 401),
                ('changed body', authorization, body.replace(b'293',b'294'), 403),
                ('missing owner payload', change_signed(authorization,self.secret,bodySha256=hashlib.sha256(b'{}').hexdigest()), b'{}', 403),
            ]
            for name, header, raw, expected in cases:
                with self.subTest(route=audience, case=name):self.assertEqual(self.ask(endpoint,raw,header),expected)
        self.assertEqual(self.received, [])
        self.assertFalse((self.root/'credential-nonces.sqlite3').exists())

    def test_both_missing_config_revoked_client_and_unavailable_policy_no_writer(self):
        for audience in ('taiko-token',):
            endpoint=self.start(audience);body,header=self.signed(audience)
            os.environ.pop('TAIKO_CREDENTIAL_CONTROL_CONFIG')
            self.assertEqual(self.ask(endpoint,body,header),503)
            os.environ['TAIKO_CREDENTIAL_CONTROL_CONFIG']=str(self.config)
            for update in [{'status':'revoked'},{'expiresAt':1},{'owners':['294']},{'audiences':[]},{'scopes':[]}]:
                client=self.policy['clients']['synthetic-operator'];old=client.copy();client.update(update);self.save()
                self.assertIn(self.ask(endpoint,body,header),[401,403])
                self.policy['clients']['synthetic-operator']=old;self.save()
            for field in ('owners', 'audiences', 'scopes'):
                client=self.policy['clients']['synthetic-operator'];old=client[field];client[field]=' '.join(old);self.save()
                self.assertEqual(self.ask(endpoint,body,header),503)
                client[field]=old;self.save()
            self.config.chmod(0o644)
            self.assertEqual(self.ask(endpoint,body,header),503);self.config.chmod(0o600)
        self.assertEqual(self.received,[])
        self.assertFalse((self.root/'credential-nonces.sqlite3').exists())

    def test_both_cross_audience_and_upstream_target_mismatch_denied(self):
        for audience in ('taiko-token',):
            endpoint=self.start(audience);body,header=self.signed(next(a for a in control.AUDIENCES if a != audience))
            self.assertEqual(self.ask(endpoint,body,header),403)
            own_body,own_header=self.signed(audience)
            mismatched=json.dumps({'token':upstream(owner=294),'ownerId':'293'},separators=(',',':')).encode()
            header=change_signed(own_header,self.secret,bodySha256=hashlib.sha256(mismatched).hexdigest())
            self.assertEqual(self.ask(endpoint,mismatched,header),403)
        self.assertEqual(self.received,[])

    def test_both_authorized_malformed_or_expired_upstream_payload_rejected(self):
        for audience in ('taiko-token',):
            endpoint=self.start(audience);_,header=self.signed(audience)
            for credential in ('synthetic-not-an-upstream-credential', upstream(expiry=1)):
                body=json.dumps({'token':credential,'ownerId':'293'},separators=(',',':')).encode()
                signed=change_signed(header,self.secret,bodySha256=hashlib.sha256(body).hexdigest())
                self.assertEqual(self.ask(endpoint,body,signed),400)
        self.assertEqual(self.received,[])
        self.assertFalse((self.root/'credential-nonces.sqlite3').exists())

    def test_concurrent_replay_is_at_most_once(self):
        endpoint=self.start('taiko-token');body,header=self.signed('taiko-token')
        with ThreadPoolExecutor(max_workers=4) as pool:statuses=list(pool.map(lambda _:self.ask(endpoint,body,header),range(8)))
        self.assertEqual(statuses.count(200),1);self.assertEqual(statuses.count(409),7)
        self.assertEqual(len(self.received),1)

    def test_actual_center_writer_preserves_config_and_makes_credential_private(self):
        endpoint=self.start('taiko-token');module,writer=self.modules['taiko-token']
        config=self.root/'synthetic-app.json';config.write_text(json.dumps({'other':'preserved','cookie':'old'}));config.chmod(0o644)
        module.CONFIG_PATH=config;module.update_cookie=writer
        body,header=self.signed('taiko-token')
        self.assertEqual(self.ask(endpoint,body,header),200)
        data=json.loads(config.read_text())
        self.assertEqual(data['other'],'preserved');self.assertEqual(data['cookie'],json.loads(body)['token'])
        self.assertEqual(config.stat().st_mode & 0o777,0o600)
        self.assertEqual(list(self.root.glob('.credential-*')),[])

    def test_center_rejects_query_without_write(self):
        port,path=self.start('taiko-token');body,header=self.signed('taiko-token')
        self.assertEqual(self.ask((port,path+'?token=synthetic-only'),body,header),400)
        self.assertEqual(self.received,[])

    def test_writer_failure_consumes_nonce_no_retry_or_diagnostics(self):
        body,header=self.signed('taiko-token');calls=[]
        def fail(token):calls.append(1);raise RuntimeError('secret diagnostic')
        with self.assertRaises(control.ControlError) as caught:control.authorized_update(header,body,'taiko-token',fail)
        self.assertEqual(caught.exception.status,503);self.assertNotIn('secret',str(caught.exception))
        with self.assertRaises(control.ControlError) as caught:control.authorized_update(header,body,'taiko-token',fail)
        self.assertEqual(caught.exception.status,409);self.assertEqual(calls,[1])

    def test_actual_installed_cli_main_envelope_and_failclosed_missing_config(self):
        cfg=self.root/'signer.json'
        cfg.write_text(json.dumps(dict(clientId='synthetic-operator',keyHex=self.secret,ownerId='293',audience='taiko-token',url='https://127.0.0.1:1/api/token')))
        cfg.chmod(0o600)
        envelope=self.root/'envelope.json';token=upstream()
        command=[sys.executable,'-I','-m','taiko_bot.cli.credential_control','--config',str(cfg),'--envelope-output',str(envelope)]
        result=subprocess.run(command,input=token.encode(),stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=15,cwd=self.root)
        self.assertEqual(result.returncode,0,'installed CLI failed')
        self.assertLess(len(result.stdout)+len(result.stderr),4096)
        self.assertNotIn(token.encode(),result.stdout+result.stderr)
        self.assertEqual(envelope.stat().st_mode & 0o777,0o600)
        consent=json.loads(envelope.read_text())
        body=json.dumps(dict(token=token,ownerId=consent['ownerId']),separators=(',',':')).encode()
        endpoint=self.start('taiko-token')
        self.assertEqual(self.ask(endpoint,body,consent['authorization']),200)
        self.assertEqual(self.ask(endpoint,body,consent['authorization']),409)
        cfg.unlink()
        denied=subprocess.run(command,input=token.encode(),stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=15,cwd=self.root)
        self.assertEqual(denied.returncode,1)
        self.assertNotIn(token.encode(),denied.stdout+denied.stderr)

if __name__ == '__main__':
    started=time.monotonic();log=io.StringIO()
    result=unittest.TextTestRunner(stream=log,verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(ControlCase))
    content=log.getvalue()
    logpath=workspace/'tests.log';logpath.write_text(content[:1048576])
    evidence=dict(schema=1,python=sys.executable,isolated=bool(sys.flags.isolated),version=version,
        moduleProof=proof,workspace=str(workspace),log=str(logpath),logSha256=hashlib.sha256(logpath.read_bytes()).hexdigest(),
        elapsedSeconds=round(time.monotonic()-started,3),tests=result.testsRun,failures=len(result.failures),errors=len(result.errors),skips=len(result.skipped),
        status='PASS' if result.wasSuccessful() else 'FAIL',productionAccess=False,upstreamRequests=False,
        scope='installed actual handler and operator CLI; unrelated public-score import stubbed; loopback HTTP, synthetic keys and files',
        limits=['not production ingress/ACL/config proof','no upstream JWT signature claim','no real external HTTPS upload'])
    args.output.parent.mkdir(parents=True,exist_ok=True)
    with args.output.open('x') as stream:json.dump(evidence,stream,indent=2);stream.write('\n')
    print(json.dumps(dict(status=evidence['status'],tests=result.testsRun,failures=len(result.failures),errors=len(result.errors),evidence=str(args.output),log=str(logpath))))
    if not result.wasSuccessful():print(content[:16000],file=sys.stderr)
    raise SystemExit(0 if result.wasSuccessful() else 1)
