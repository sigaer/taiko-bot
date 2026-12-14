"""Only missing (song,difficulty) keys of the pinned model are eligible for simulation."""
import csv
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path('/opt/taiko-da2/final-1214')
ENGINE = Path('/opt/taiko-da2/random-model')
RUN = 'f7871147-2b02-4316-a7df-3dd104669a0f'
MODEL = 'ourtaiko-v2-62a3a597'
NAMES = ['subConstant1','mainConstant','subConstant2','stamina','handspeed','burst','complex','rhythm']


def summary(values, base, core):
    stats = core.statistics(values, base)
    lo, hi = stats['mean_delta_ci95_normal']
    return dict({k:stats[k] for k in ('mean','median','std','p10','p25','p75','p90','min','max')},
                probability=stats['probability_gt_original_tolerance_1e-9'],ciLow=lo,ciHigh=hi)


def calculate(rows):
    sys.path.extend(map(str,(ENGINE,ROOT/'bot',ROOT/'lib')))
    import experiment_core as core
    from run_experiment import get_chart, normalize_courses, read_tja_text, single_levels
    calc, pipeline = core.load_calculator()
    for row in rows:
        song = row['song']
        sid, diff = int(row['song_id']),row['difficulty']
        try:
            root = ROOT / 'charts' / song.get('resource_source','ese')
            path = root/song['tja_path']
            if root.name not in ('ese','ourtaiko') or not path.is_relative_to(root) or path.resolve(strict=True)!=path or path.stat().st_size>524288:
                raise ValueError('invalid chart')
            text = normalize_courses(read_tja_text(str(path)))
            parsed = subprocess.run([ROOT/'node',core.RUNTIME/'analyze.mjs'],input=text,text=True,
                                    capture_output=True,check=True,timeout=12)
            chart = dict(raw=json.loads(parsed.stdout),levels=single_levels(text))
            gaps, types, identity = get_chart(dict(difficulty=diff,totalNotes=row['total_notes']),song,chart,calc)
            if identity['catalog_note_count_conflict']:
                raise ValueError('note count')
            inv=core.invariant_metrics(gaps,calc,pipeline)
            results,_,_,_=core.simulate(sid,diff,types,core.compile_compound(gaps),inv,pipeline)
            base={name:row[key] for name,key in zip(NAMES,core.FIELDS)}
            item=dict(songId=sid,difficulty=diff,title=row['title'],totalNotes=len(types),
                      tjaHash=hashlib.sha256(path.read_bytes()).hexdigest(),side='single',
                      course=identity['course'],branch=identity['branch'],original=base,flags=[])
            for mode,values in results.items():
                item[mode]={name:summary(values[:,i],base[name],core) for i,name in enumerate(NAMES)}
            print(json.dumps(item,allow_nan=False))
        except (ValueError,OSError,subprocess.SubprocessError,KeyError,TypeError) as exc:
            print('excluded',sid,diff,type(exc).__name__,file=sys.stderr)


def query(sql):
    command = ['runuser','-u','taiko-pg','--','/opt/taiko-pg/16.16/bin/psql','-XwqAt',
               '-h','/run/taiko-da2-pg','-p','55432','-d','taiko_da2','-U','taiko_db_admin','-v','ON_ERROR_STOP=1']
    return subprocess.check_output(command,input=sql,text=True,cwd='/')


def missing():
    if query("SELECT system_identifier FROM pg_control_system()").strip()!='7719078179474263129':
        raise RuntimeError('wrong cluster')
    sql=f"FROM catalog.random_v2 WHERE run_id='{RUN}'"
    if query(f"SELECT convert_from(manifest,'UTF8')::json->>'model' {sql}").strip()!=MODEL:
        raise RuntimeError('unrecognized model')
    done=set()
    for name in ['summary','skipped']:
        raw=query(f"SELECT convert_from({name},'UTF8') {sql}").lstrip('\ufeff')
        for record in csv.DictReader(io.StringIO(raw)):
            done.add((int(record['id']),record['difficulty']))
    if len(done)!=6160:
        raise RuntimeError('incomplete baseline')
    rows=query(f"""SELECT (to_jsonb(c)||jsonb_build_object('song',i.attributes))::text
      FROM catalog.v2_chart c JOIN catalog.item i ON c.run_id=i.run_id AND i.name='song_data.json'
      AND c.song_id::text=i.attributes->>'id' LEFT JOIN catalog.random_v2_increment a
      ON (a.run_id,a.song_id,a.difficulty)=(c.run_id,c.song_id,c.difficulty) AND a.model='{MODEL}'
      WHERE c.run_id='{RUN}' AND a.song_id IS NULL""")
    pending={}
    for line in rows.splitlines():
        row=json.loads(line)
        key=(row['song_id'],row['difficulty'])
        if key not in done:
            pending[key]=None if key in pending else row
    return {k:v for k,v in pending.items() if v}


def publish():
    pending=missing()
    print('missing',len(pending))
    if not pending:
        return
    total=len(pending)
    if total>64:
        raise RuntimeError('unexpected batch size')
    command=['systemd-run','--quiet','--wait','--pipe','--collect','-p','User=taiko-viewer',
             '-p','PrivateNetwork=yes','-p','ProtectHome=yes','-p','ProtectSystem=strict',
             '-p','PrivateTmp=yes','-p','NoNewPrivileges=yes','-p','WorkingDirectory=/tmp',
             '/usr/bin/python3','-IB',str(ENGINE/'random_increment.py'),'--compute']
    raw=subprocess.check_output(command,input=json.dumps(list(pending.values())),text=True)
    for line in raw.splitlines():
        item=json.loads(line)
        sid,diff=item['songId'],item['difficulty']
        if diff not in ('hard','oni','edit') or type(sid) is not int:
            raise ValueError('unknown chart')
        row=pending.pop((sid,diff))
        if len(item['small'])!=8 or len(item['large'])!=8 or row['total_notes']!=item['totalNotes']:
            raise ValueError('invalid result')
        encoded=line.encode().hex()
        print(sid,diff,row['total_notes'],query(f"""INSERT INTO catalog.random_v2_increment
            (run_id,model,song_id,difficulty,result) VALUES ('{RUN}','{MODEL}',{int(sid)},'{diff}',
            convert_from(decode('{encoded}','hex'),'UTF8')::jsonb) ON CONFLICT DO NOTHING
            RETURNING 'published'""").strip())
    if '--reload' in sys.argv and len(pending)<total:
        subprocess.run(['systemctl','try-restart','taiko-da2@viewer.service'],check=True)
    if pending:
        raise RuntimeError('unresolved charts')


if __name__=='__main__':
    if sys.argv[1:]==['--compute']:
        calculate(json.load(sys.stdin))
    elif sys.argv[1:] in (['--apply'],['--apply','--reload']):
        publish()
    else:
        raise SystemExit(64)
