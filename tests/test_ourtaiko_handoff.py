"""Synthetic source projections and real PostgreSQL destination constraints.

Run only against a disposable Unix-socket cluster created for this test.
"""
from collections import defaultdict
import hashlib
import io
import json
import os
from pathlib import Path
import unittest
from uuid import uuid4

import psycopg2
from psycopg2 import sql
from psycopg2.extras import Json

from da2.score import COLUMNS, _project
from scripts.ourtaiko_handoff.export import generate
from scripts.ourtaiko_handoff.model import project_catalog, project_score

ROOT = Path(__file__).resolve().parents[1]
RUN = str(uuid4())
SONG = {'id': 1032, 'nijiiro_id': 1032, 'song_name': "曲名 ' \\ ; DROP SCHEMA public; --",
        'song_name_jp': 'Emma', 'legacy_ids': [1429], 'ourtaiko_ids': ['uuid-chart'],
        'level_1': 0, 'level_2': '-', 'level_3': '-', 'level_4': 7, 'level_5': 10,
        'bpm': '166.5-333', 'max_combo': [None,None,None,571,1074],
        'ourtaiko_difficulties': [{'difficulty': 4,'level': 7,'side':'single'},
                                 {'difficulty': 4,'level': 8,'side':'p1'}]}
OWNERS = [{'source_id':'synthetic', 'ourtaiko_user_id':"u'\\; DELETE FROM public.users; --",
           'account_kind':'real', 'region':'cn'},
          {'source_id':'sealed', 'ourtaiko_user_id':'u2', 'account_kind':'manual','region':'unknown'}]


class ModelTests(unittest.TestCase):
    def test_chart_absence_duet_and_legacy(self):
        _, charts, ids, aliases = project_catalog([SONG])
        self.assertNotIn((1032,1,'single'), charts)
        self.assertIn((1032,4,'p1'), charts)
        row, error = project_score({'song_no':1429,'level':4,'high_score':None,'ng_cnt':'0'},charts,aliases)
        self.assertIsNone(error)
        self.assertEqual(row[:3], (1032,4,'single'))
        self.assertIsNone(row[3])
        self.assertEqual(project_score({'song_no':True,'level':4},charts,aliases)[1], 'invalid_song_or_course')

    def test_ambiguous_catalog_fails(self):
        with self.assertRaises(ValueError):
            project_catalog([SONG,SONG])
        with self.assertRaises(ValueError):
            project_catalog([SONG,dict(SONG,id=777)])


@unittest.skipUnless(os.getenv('DA2_HANDOFF_QA_SOCKET'), 'requires disposable handoff QA cluster')
class PostgresTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.args = dict(host=os.environ['DA2_HANDOFF_QA_SOCKET'], port=55439,
                        dbname='ourtaiko_handoff_test', user='postgres')
        cls.conn = psycopg2.connect(**cls.args)
        with cls.conn, cls.conn.cursor() as cur:
            cur.execute("SELECT current_database(),current_setting('data_directory'),inet_server_addr()")
            db, directory, addr = cur.fetchone()
            if db != 'ourtaiko_handoff_test' or not directory.startswith('/var/tmp/ourtaiko-handoff-qa-') or addr is not None:
                raise ValueError('not the disposable handoff test cluster')
            cur.execute('DROP SCHEMA IF EXISTS ourtaiko_handoff CASCADE; DROP SCHEMA IF EXISTS catalog CASCADE; DROP SCHEMA IF EXISTS score CASCADE; CREATE SCHEMA catalog; CREATE SCHEMA score')
            meta = json.loads((ROOT/'docs/ourtaiko-postgresql/production-metadata.json').read_text())
            tables = defaultdict(list)
            for row in meta['columns']:
                tables[row['schema'],row['name']].append(row)
            for (schema,name), fields in tables.items():
                definitions = [sql.SQL('{} {}').format(sql.Identifier(f['column']),sql.SQL(f['type'])) for f in fields]
                cur.execute(sql.SQL('CREATE TABLE {}.{} ({})').format(sql.Identifier(schema),sql.Identifier(name),sql.SQL(',').join(definitions)))
            for name in ('chart_score','field_value'):
                cols = ','.join('c.'+k for k in COLUMNS[name][2:])
                cur.execute(f'CREATE VIEW score.{name} AS SELECT d.run_id,d.partition_key,d.source_id,d.digest,{cols} FROM score.document_key d JOIN score.{name}_compact c USING(document_id)')
            cur.execute('INSERT INTO catalog.release(run_id,revision) VALUES (%s,%s)',(RUN,'revision-1'))
            cur.execute('INSERT INTO catalog.dataset(run_id,name,digest,row_count) VALUES (%s,%s,%s,1)',(RUN,'song_data.json','public-digest'))
            cur.execute('INSERT INTO catalog.item(run_id,name,ordinal,song_id,attributes) VALUES (%s,%s,0,%s,%s)',(RUN,'song_data.json','1032',Json(SONG)))
            cur.execute('INSERT INTO catalog.song_alias VALUES (%s,1429,1032)',(RUN,))
            cls.seed(cur,'synthetic','managed')
            cls.seed(cur,'sealed','current_only')

    @classmethod
    def seed(cls, cur, source, kind):
        partition = 'score/'+hashlib.sha256(source.encode()).hexdigest()
        version = 'a'*32 if kind=='managed' else 'legacy'
        cur.execute('INSERT INTO score.partition(run_id,partition_key,status) VALUES (%s,%s,%s)',(RUN,partition,'verified'))
        cur.execute('INSERT INTO score.source VALUES (%s,%s,%s,%s,true)',(RUN,partition,source,kind))
        current = {'profile':{'name':'合成用户'},'achievement':{},'songs':[
            {'song_no':1429,'level':4,'high_score':900000,'ng_cnt':None,'option_flg':[1.5,0,'0','10'],
             'extension':{'key/with~escape': None}}]}
        digest = cls.document(cur,source,partition,version,'current',0,current,'implicit_full')
        if kind=='managed':
            cur.execute('INSERT INTO score.head VALUES (%s,%s,%s,%s,1)',(RUN,partition,source,version))
            cls.document(cur,source,partition,version,'history/data_20261201_010000_000001.json',1,
                {'_meta':{'full':True},'profile':{},'achievement':{},'songs':[]},'full')
            cls.document(cur,source,partition,version,'history/data_20261202_010000_000001.json',2,
                {'_meta':{'full':False},'songs':[],'songs_removed':[[1429,4]]},'delta')
        else:
            cur.execute('INSERT INTO score.current_seal(run_id,partition_key,source_id,revision,digest) VALUES (%s,%s,%s,%s,%s)',
                        (RUN,partition,source,version,digest))
        raw = json.dumps({'_meta':{'full':False},'songs':[],'songs_removed':[[1429,5]]},ensure_ascii=False)
        sha = hashlib.sha256(raw.encode()).hexdigest()
        cur.execute('INSERT INTO score.history_recovery(run_id,partition_key,source_id,baseline_digest,version) VALUES (%s,%s,%s,%s,%s)',
                    (RUN,partition,source,digest,'recovery-v1'))
        cur.execute('INSERT INTO score.native_origin(run_id,partition_key,source_id,baseline_digest) VALUES (%s,%s,%s,%s)',
                    (RUN,partition,source,digest))
        for i, name in enumerate(('history/data_old.json','history/data_deleted.json')):
            cur.execute('''INSERT INTO score.history_snapshot
                (run_id,partition_key,source_id,ordinal,logical_name,time_basis,mtime_ns,ctime_ns,kind,digest,byte_size,payload)
                VALUES (%s,%s,%s,%s,%s,'file-mtime',0,0,'delta',%s,%s,%s)''',
                (RUN,partition,source,i,name,sha,len(raw.encode()),raw))
        cur.execute('INSERT INTO score.tombstone VALUES (%s,%s,%s,%s,%s)',
                    (RUN,partition,source,version,'history/data_deleted.json'))

    @classmethod
    def document(cls,cur,source,partition,version,name,ordinal,payload,state):
        digest = hashlib.sha256(json.dumps(payload).encode()).hexdigest()
        cur.execute('SELECT COALESCE(max(document_id),0)+1 FROM score.document_key')
        document_id = cur.fetchone()[0]
        cur.execute('INSERT INTO score.document_key VALUES (%s,%s,%s,%s,%s)',(document_id,RUN,partition,source,digest))
        cur.execute('''INSERT INTO score.observation
            (run_id,partition_key,source_id,revision,ordinal,logical_name,digest,mtime_ns,ctime_ns,full_state,time_basis)
            VALUES (%s,%s,%s,%s,%s,%s,%s,0,0,%s,'file-mtime')''',
            (RUN,partition,source,version,ordinal,name,digest,state))
        rows = {k:[] for k in COLUMNS}
        _project(payload,(source,digest),rows,set())
        for name in ('chart_score','field_value'):
            columns = COLUMNS[name][2:]+('document_id',)
            query = f"INSERT INTO score.{name}_compact ({','.join(columns)}) VALUES ({','.join(['%s']*len(columns))})"
            for row in rows[name]:
                cur.execute(query,(*row[2:],document_id))
        return digest

    def setUp(self):
        with self.conn, self.conn.cursor() as cur:
            cur.execute('DROP SCHEMA IF EXISTS ourtaiko_handoff CASCADE')

    def export(self,owners=OWNERS,history=True,allow=False):
        stream=io.StringIO()
        with psycopg2.connect(**self.args) as conn:
            conn.set_session(readonly=True,isolation_level='REPEATABLE READ')
            with conn.cursor() as cur:
                result=generate(cur,stream,RUN,owners,history=history,allow_unmapped=allow)
        return stream.getvalue(),result

    def test_full_migration_and_replay_rollback(self):
        body, result = self.export()
        with self.conn.cursor() as cur:
            cur.execute(body)
            cur.execute('SELECT song_id,course,high_score,ng_cnt,raw_row FROM ourtaiko_handoff.chart_score ORDER BY source_id')
            rows = cur.fetchall()
            self.assertEqual(len(rows),2)
            self.assertEqual(rows[0][:4],(1032,4,900000,None))
            self.assertEqual(rows[0][4]['extension'],{'key/with~escape':None})
            cur.execute("SELECT count(*) FROM ourtaiko_handoff.snapshot WHERE state='delta'")
            self.assertEqual(cur.fetchone()[0],3)
            cur.execute("SELECT count(*) FROM ourtaiko_handoff.snapshot WHERE snapshot_key LIKE '%%deleted%%'")
            self.assertEqual(cur.fetchone()[0],0)
            cur.execute('SELECT title FROM ourtaiko_handoff.song')
            self.assertEqual(cur.fetchone()[0],SONG['song_name'])
            cur.execute('SELECT ourtaiko_user_id FROM ourtaiko_handoff.source_account WHERE source_id=%s',('synthetic',))
            self.assertEqual(cur.fetchone()[0],OWNERS[0]['ourtaiko_user_id'])
        self.assertEqual(result['snapshot'],6)
        with self.assertRaises(psycopg2.IntegrityError), self.conn.cursor() as cur:
            cur.execute(body)
        self.conn.rollback()
        with self.conn, self.conn.cursor() as cur:
            cur.execute('SELECT count(*) FROM ourtaiko_handoff.batch')
            self.assertEqual(cur.fetchone()[0],1)
            with self.assertRaises(psycopg2.IntegrityError):
                cur.execute('UPDATE ourtaiko_handoff.chart_score SET song_id=9999')
        self.conn.rollback()

    def test_catalog_only(self):
        body,result=self.export(owners=[],history=False)
        with self.conn,self.conn.cursor() as cur:
            cur.execute(body)
            cur.execute('SELECT count(*) FROM ourtaiko_handoff.source_account')
            self.assertEqual(cur.fetchone()[0],0)
        self.assertEqual(result['song'],1)

    def test_unknown_and_tombstoned_current_fail(self):
        with self.assertRaises(ValueError):
            self.export(owners=[dict(OWNERS[0],source_id='missing')])
        with self.conn,self.conn.cursor() as cur:
            cur.execute('INSERT INTO score.tombstone VALUES (%s,%s,%s,%s,%s)',
                (RUN,'score/'+hashlib.sha256(b'synthetic').hexdigest(),'synthetic','a'*32,'current'))
        try:
            with self.assertRaises(ValueError): self.export()
        finally:
            with self.conn,self.conn.cursor() as cur:
                cur.execute("DELETE FROM score.tombstone WHERE logical_name='current'")

    def test_unmatched_requires_explicit_quarantine(self):
        from unittest.mock import patch
        from scripts.ourtaiko_handoff import export
        def unresolved(row,charts,aliases): return None,'missing_catalog_chart'
        with patch.object(export,'project_score',unresolved):
            with self.assertRaises(ValueError): self.export()
            body,result=self.export(allow=True)
        with self.conn,self.conn.cursor() as cur:
            cur.execute(body)
            cur.execute('SELECT count(*) FROM ourtaiko_handoff.unresolved_score')
            self.assertEqual(cur.fetchone()[0],2)
        self.assertEqual(result['unresolved_score'],2)

    def test_cli_atomic_private_output(self):
        import subprocess
        import sys
        import tempfile
        with tempfile.TemporaryDirectory(prefix='ourtaiko-cli-') as directory:
            root=Path(directory)
            service=root/'pg_service.conf'
            service.write_text('[handoff_qa]\nhost='+self.args['host']+'\nport=55439\nuser=postgres\ndbname=ourtaiko_handoff_test\n')
            mapping=root/'owners.json'
            mapping.write_text(json.dumps(OWNERS))
            output=root/'migration.sql'
            env=dict(os.environ,PGSERVICEFILE=str(service))
            command=[sys.executable,'-B','-m','scripts.ourtaiko_handoff.export',
                     '--source-service','handoff_qa','--source-run',RUN,'--owners',str(mapping),
                     '--include-history','--output',str(output)]
            result=subprocess.run(command,cwd=ROOT,env=env,capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertEqual(output.stat().st_mode & 0o777,0o600)
            before=output.read_bytes()
            again=subprocess.run(command,cwd=ROOT,env=env,capture_output=True,text=True)
            self.assertNotEqual(again.returncode,0)
            self.assertEqual(output.read_bytes(),before)
            mapping.write_text(json.dumps([dict(OWNERS[0],source_id='missing')]))
            failed=root/'failed.sql'
            command[-1]=str(failed)
            result=subprocess.run(command,cwd=ROOT,env=env,capture_output=True,text=True)
            self.assertNotEqual(result.returncode,0)
            self.assertFalse(failed.exists())
            self.assertEqual(list(root.glob('.ourtaiko-*')),[])

    @classmethod
    def tearDownClass(cls):
        cls.conn.close()


if __name__=='__main__': unittest.main()
