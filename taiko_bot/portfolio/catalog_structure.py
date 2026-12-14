"""Player-independent, revision-bound structure for every offered China chart."""
import gzip
from hashlib import sha256
import json
import os
import re
from pathlib import Path
import tempfile

from .contracts import plain
from .precision_timeline import analyze
from .specialist_burst import short_runs
from .stimulus_p2 import _measure
from . import practice_structure_limits
from taiko_bot.recommendation_pilot.rhythm_patterns_r18 import extract_rhythm_patterns

OFFICIAL = 'https://wl-taiko.wahlap.net/api/user/all/songs'
SCHEMA = 'cn-specialist-structure/1'


def encode(value):
    return json.dumps(value,ensure_ascii=False,allow_nan=False,sort_keys=True,separators=(',',':')).encode()


def algorithm_revision():
    import inspect
    from sakura_taiko_core.parser import tja
    from taiko_bot.recommendation_pilot.technical_features_r13 import _selected
    digest=sha256()
    for function in (build, analyze, short_runs, _measure, extract_rhythm_patterns, _selected, tja):
        digest.update(Path(inspect.getfile(function)).read_bytes())
    digest.update(Path(practice_structure_limits.__file__).read_bytes())
    return digest.hexdigest()


def offered_charts(authority, official, songs):
    if official.get('source')!=OFFICIAL or official.get('complete') is not True:
        raise ValueError('complete Wahlap official catalog required')
    catalog={int(song['id']):song for song in songs}
    for entry in authority.values():
        if not entry['exists'] or entry['policies']['cn_current_playable']['eligible'] is not True:
            continue
        sid,course=entry['sourceSongId'],entry['difficulty']
        cid=f'song:{sid}:course:{course}'
        if entry['chartId']!=cid or course not in range(1,6):
            raise ValueError('invalid official chart identity')
        song=catalog.get(sid,{})
        notes=song.get('max_combo') or []
        total=notes[course-1] if len(notes)>=course else None
        yield dict(id=cid,song=sid,course=course,title=song.get('song_name') or entry.get('title') or cid,
                   stars=entry['officialStar'],notes=int(total) if str(total).isdigit() else None,
                   path=song.get('tja_path') or '')


def single_source(raw,course):
    """Select the uniquely declared SINGLE section, retaining its original headers."""
    from taiko_bot.recommendation_pilot.technical_features_r13 import _selected
    try:
        text=raw.decode('utf-8-sig')
    except UnicodeDecodeError:
        text=raw.decode('cp932')
    header,lines=_selected(text,('Easy','Normal','Hard','Oni','Edit')[course-1])
    style='SINGLE'
    common=[]
    single=[]
    active=False
    for line in lines:
        if line.upper().startswith('STYLE:'):
            style=line.split(':',1)[1].strip().upper()
        elif line.upper().startswith('#START'):
            active=True
            if style=='SINGLE':
                if line.upper()!='#START' or single:
                    raise ValueError('ambiguous_single_course')
                single=['#START']
        elif line.upper()=='#END':
            if active and style=='SINGLE':
                single.append('#END')
            active=False
        elif style=='SINGLE':
            if active:
                if not re.match(r'^#LYRIC(?:\s|$)',line,re.I):
                    single.append(line)
            elif not single:
                common.append(line)
    if not single or single[-1]!='#END':
        raise ValueError('incomplete_single_course')
    return header+common,single[1:-1]


def measure(chart,raw,source_hash):
    from sakura_taiko_core.parser.tja import _expand_branches
    kwargs=dict(canonical_chart_id=chart['id'],expected_level=chart['stars'],expected_notes=chart['notes'])
    seq=extract_rhythm_patterns(raw,**kwargs)
    if seq['status']!='available' and seq.get('reason') in (
            'branch_semantics_unknown','double_or_ambiguous_start','unsupported_timing_command:LYRIC'):
        headers,body=single_source(raw,chart['course'])
        branched,paths=_expand_branches(body)
        def extract(lines,notes):
            derived=('\n'.join([*headers,'#START',*lines,'#END'])+'\n').encode()
            derived_seq=extract_rhythm_patterns(derived,**dict(kwargs,expected_notes=notes))
            if derived_seq['status']!='available':
                raise ValueError(derived_seq.get('reason','unavailable'))
            derived_seq['sourceHash']=source_hash
            return derived_seq
        if branched:
            routes={}
            for name,lines in paths.items():
                notes=sum(sum(token in '1234' for token in line) for line in lines if not line.startswith('#'))
                seq=extract(lines,notes)
                routes[name]=features(dict(chart,notes=notes),seq,source_hash)
            if set(routes)!={'N','E','M'} or chart['notes'] not in {r['timing']['notes'] for r in routes.values()}:
                return dict(error='branch_catalog_note_count_mismatch')
            return dict(error='branch_route_unspecified',routes=routes)
        seq=extract(body,chart['notes'])
    if seq['status']!='available':
        return dict(error=seq.get('reason','unavailable'))
    return features(chart,seq,source_hash)


def features(chart,sequence,source_hash):
    sequence.update(eligibleForProfile=True,extractionStatus='successful')
    timing=analyze(sequence,chart['id'],source_hash,chart['notes'])
    # The compact index retains the local windows, positions and subdivisions needed
    # to audit a training decision, without copying original TJA text or note streams.
    events=sequence['events']
    signature=[[round(e['seconds']-events[0]['seconds'],6),e['note']] for e in events]
    return dict(timing=timing,stimulus=plain(_measure(sequence)),
                burst=dict(short_runs(events),sourceHash=source_hash),
                noteSignature=sha256(encode(signature)).hexdigest())


def read_index(path):
    from da2 import compute
    if compute.run_id():
        return compute.index(path)
    with gzip.open(path,'rb') as stream:
        header=json.loads(next(stream))
        if header.get('schema')!=SCHEMA:
            raise ValueError('invalid structure index schema')
        digest=sha256()
        rows={}
        for line in stream:
            value=json.loads(line)
            if 'dataHash' in value:
                if (value['dataHash']!=digest.hexdigest() or len(rows)!=header['count']
                        or stream.read(1)):
                    raise ValueError('incomplete structure index')
                return header,rows
            digest.update(line)
            if value['id'] in rows:
                raise ValueError('duplicate chart identity')
            rows[value['id']]=value
    raise ValueError('missing index footer')


def build(charts,root,path,catalog_revision,official,previous=None,asset_root=None):
    root=root.resolve()
    charts=sorted(charts,key=lambda c:(c['song'],c['course']))
    if not charts or len({c['id'] for c in charts})!=len(charts):
        raise ValueError('empty or ambiguous catalog')
    version=algorithm_revision()
    old={}
    if previous:
        old_header,old=read_index(previous)
        if old_header['algorithm']!=version:
            old={}
    header=dict(schema=SCHEMA,algorithm=version,count=len(charts),catalogRevision=catalog_revision,
                offeredHash=sha256(encode(charts)).hexdigest(),official=official)
    path.parent.mkdir(parents=True,exist_ok=True)
    stats=dict(offered=len(charts),indexed=0,reused=0,errors={})
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
        temp=Path(f.name)
    try:
        with gzip.open(temp,'wb',compresslevel=3) as stream:
            stream.write(encode(header)+b'\n')
            digest=sha256()
            for chart in charts:
                row=dict(chart)
                try:
                    rel=Path(row['path'])
                    target=(root/rel).resolve()
                    if not row['path'] or rel.is_absolute() or not target.is_relative_to(root):
                        raise ValueError('missing_or_invalid_mapped_path')
                    if not target.is_file() and asset_root and re.fullmatch(r'[0-9a-f]{32}/[0-9a-f]{64}\.tja',rel.as_posix()):
                        target=(asset_root/rel).resolve()
                        if not target.is_relative_to(asset_root.resolve()):
                            raise ValueError('invalid_asset_path')
                    raw=target.read_bytes()
                    if re.fullmatch(r'[0-9a-f]{64}',rel.stem) and sha256(raw).hexdigest()!=rel.stem:
                        raise ValueError('content_address_mismatch')
                    row['sourceHash']=sha256(raw).hexdigest()
                    prior=old.get(row['id'])
                    if prior and all(prior.get(k)==row[k] for k in ('sourceHash','course','stars','notes')):
                        row.update({k:v for k,v in prior.items() if k not in row})
                        stats['reused']+=1
                    else:
                        row.update(measure(row,raw,row['sourceHash']))
                except (ValueError,TypeError,KeyError,IndexError,ArithmeticError,OSError) as exc:
                    row['error']=type(exc).__name__ if isinstance(exc,OSError) else str(exc)
                if 'error' in row:
                    reason=row['error']
                    stats['errors'][reason]=stats['errors'].get(reason,0)+1
                else:
                    stats['indexed']+=1
                line=encode(row)+b'\n'
                stream.write(line)
                digest.update(line)
            stream.write(encode(dict(dataHash=digest.hexdigest()))+b'\n')
        os.replace(temp,path)
    finally:
        temp.unlink(missing_ok=True)
    return stats
