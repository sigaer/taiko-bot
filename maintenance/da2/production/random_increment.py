"""Simulate absent keys and changed note counts, preserving the original model and inputs."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path('/opt/taiko-da2/runtime')
ENGINE = Path('/opt/taiko-da2/random-model')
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
            root = (ROOT / 'charts').resolve() / (song.get('resource_source') or 'ese')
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


def pending():
    from da2 import runtime
    import csv
    import io
    with runtime.session('catalog', readonly=True) as cur:
        run = runtime.run_id()
        cur.execute('SELECT manifest,summary,skipped FROM catalog.random_v2 WHERE run_id=%s', (run,))
        manifest, raw, skipped = cur.fetchone()
        if json.loads(bytes(manifest))['model'] != MODEL:
            raise RuntimeError('unrecognized model')
        done = {(int(x['id']), x['difficulty']): int(x['totalNotes'])
                for x in csv.DictReader(io.StringIO(bytes(raw).decode('utf-8-sig')))}
        for x in csv.DictReader(io.StringIO(bytes(skipped).decode('utf-8-sig'))):
            done[int(x['id']), x['difficulty']] = None
        cur.execute("""SELECT song_id,difficulty,result->>'totalNotes' FROM catalog.random_v2_increment
            WHERE run_id=%s AND model=%s""", (run, MODEL))
        increments = {(sid, diff): int(notes) for sid, diff, notes in cur}
        # Simulate exactly the published V2 chart set. Song/title/note count come
        # from the six-table model; V2 baseline constants still come from the old
        # constants projection until Phase 2 B1 replaces them.
        cur.execute("""SELECT jsonb_build_object(
              'song_id', c.song_id,
              'difficulty', CASE c.course WHEN 3 THEN 'hard' WHEN 4 THEN 'oni' WHEN 5 THEN 'edit' END,
              'title', s.title,
              'total_notes', c.notes,
              'sub_constant_1', v.sub_constant_1,
              'main_constant', v.main_constant,
              'sub_constant_2', v.sub_constant_2,
              'stamina', v.stamina,
              'handspeed', v.handspeed,
              'burst', v.burst,
              'complex', v.complex,
              'rhythm', v.rhythm)
            FROM da2_slim.chart c
            JOIN da2_slim.song s ON s.id=c.song_id
            JOIN catalog.v2_chart v ON v.run_id=%s AND v.song_id=c.song_id
              AND v.difficulty=CASE c.course WHEN 3 THEN 'hard' WHEN 4 THEN 'oni' WHEN 5 THEN 'edit' END
            WHERE c.side='single' AND c.course IN (3,4,5) AND c.rating_constant IS NOT NULL""", (run,))
        result = {}
        for row, in cur:
            key = row['song_id'],row['difficulty']
            n = row['total_notes']
            if n == increments.get(key) or done.get(key, -1) in (n, None):
                continue
            result[key] = None if key in result else row
        pending_rows = [row for row in result.values() if row]
        if not pending_rows:
            return []
        song_ids = sorted({row['song_id'] for row in pending_rows})
        cur.execute("""SELECT id, extra->>'tja_path', title FROM da2_slim.song WHERE id=ANY(%s)""",
                    (song_ids,))
        songs = {
            sid: {
                'id': sid,
                'tja_path': tja_path or '',
                'song_name': title,
                'resource_source': 'ese',
                'max_combo': ['-'] * 5,
                **{f'level_{level}': '-' for level in range(1, 6)},
            }
            for sid, tja_path, title in cur
        }
        cur.execute("""SELECT song_id,course,stars,notes FROM da2_slim.chart
            WHERE side='single' AND course BETWEEN 1 AND 5 AND song_id=ANY(%s)""", (song_ids,))
        for sid, course, stars, notes in cur:
            song = songs.get(sid)
            if song is None:
                continue
            song[f'level_{course}'] = stars
            song['max_combo'][course - 1] = notes if notes is not None else '-'
        for row in pending_rows:
            row['song'] = songs[row['song_id']]
        return pending_rows


def save():
    from da2 import runtime
    saved = 0
    for line in sys.stdin:
        with runtime.session('catalog') as cur:
            cur.execute('SELECT catalog.save_random_chart(%s::jsonb)', (line,))
            saved += int(cur.fetchone()[0])
    print(saved)


def worker(mode, data=''):
    command=['systemd-run','--quiet','--wait','--pipe','--collect','-p','User=taiko-worker',
             '-p','PrivateNetwork=yes','-p','ProtectHome=yes','-p','ProtectSystem=strict',
             '-p','PrivateTmp=yes','-p','NoNewPrivileges=yes','-p','WorkingDirectory=/tmp',
             '-p','SupplementaryGroups=taiko-db','-p','EnvironmentFile=/etc/taiko-da2/instance.env',
             '-p','EnvironmentFile=/etc/taiko-da2/accepted-run.env','-p','EnvironmentFile=/etc/taiko-da2/internal.env',
             '--setenv=TAIKO_DA2_MODE=production','--setenv=TAIKO_DA2_SERVICE=worker','--setenv=HOST=127.0.0.1',
             '-p','LoadCredentialEncrypted=da2-worker:/etc/credstore.encrypted/taiko-da2/da2-worker',
             '/opt/taiko-da2/bot-env/bin/python','-IB',str(Path(__file__).resolve()),mode]
    return subprocess.check_output(command,input=data,text=True)


def publish():
    rows=json.loads(worker('--pending'))
    print('charts to simulate',len(rows))
    if not rows:
        return
    command=['systemd-run','--quiet','--wait','--pipe','--collect','-p','User=taiko-viewer',
             '-p','PrivateNetwork=yes','-p','ProtectHome=yes','-p','ProtectSystem=strict',
             '-p','PrivateTmp=yes','-p','NoNewPrivileges=yes','-p','WorkingDirectory=/tmp',
             '/usr/bin/python3','-IB',str(ENGINE/'random_increment.py'),'--compute']
    raw=subprocess.check_output(command,input=json.dumps(rows),text=True)
    saved=int(worker('--save',raw))
    print('published',saved)
    if '--reload' in sys.argv and saved:
        subprocess.run(['systemctl','try-restart','taiko-da2@viewer.service'],check=True)
    if len(raw.splitlines())<len(rows):
        raise RuntimeError('unresolved charts')


if __name__=='__main__':
    if sys.argv[1:]==['--compute']:
        calculate(json.load(sys.stdin))
    elif sys.argv[1:]==['--pending']:
        print(json.dumps(pending()))
    elif sys.argv[1:]==['--save']:
        save()
    elif sys.argv[1:] in (['--apply'],['--apply','--reload']):
        publish()
    else:
        raise SystemExit(64)
