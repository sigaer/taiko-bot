"""Hash only the exported chart manifest's explicit TJA paths, without a scan."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from taiko_bot.recommendation_pilot.agent_cohort import load_agent_package
from taiko_bot.recommendation_pilot.chart_mapping_r14 import map_snapshot


def main():
    parser=argparse.ArgumentParser()
    for key in ('artifact','authority','rules','path-map','tja-root','output'):
        parser.add_argument('--'+key,type=Path,required=True)
    args=parser.parse_args()
    output=args.output.resolve();root=args.tja_root.resolve()
    if output.is_relative_to(ROOT) or output.is_relative_to(root) or output.is_relative_to(Path('/home/sigaer/taiko')):
        raise ValueError('Private output outside source/business trees required')
    snapshot=load_agent_package(args.artifact.read_bytes())
    authority=json.loads(args.authority.read_text());rules=json.loads(args.rules.read_text())
    paths=json.loads(args.path_map.read_text());sources={};cache={};source_paths={}
    for row in snapshot.charts:
        relative=paths.get(str(row.song_id))
        if not isinstance(relative,str):continue
        path=(root/relative).resolve()
        if not path.is_relative_to(root) or not path.is_file():continue
        if path not in cache:
            with path.open('rb') as stream:data=stream.read(2*1024*1024+1)
            if len(data)>2*1024*1024:continue
            cache[path]=data
        key=f'{row.song_id}:{row.level}';sources[key]=cache[path];source_paths[key]=relative
    result=map_snapshot(snapshot,authority,rules,sources=sources)
    from taiko_bot.recommendation_pilot import chart_mapping_r14 as mapper
    result['provenance']=dict(inputHashes={str(p.resolve()):sha256(p.read_bytes()).hexdigest()
        for p in (args.artifact,args.authority,args.rules,args.path_map)},
        mapperSha256=sha256(Path(mapper.__file__).read_bytes()).hexdigest(),
        scope='exported manifest paths only; no directory traversal',
        readDistinctTjaFiles=len(cache),readChartRows=len(sources),sourcePaths=source_paths)
    output.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    with os.fdopen(os.open(output,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),'w') as stream:
        json.dump(result,stream,ensure_ascii=False,indent=2);stream.write('\n')
    print(json.dumps(result['coverage']))


if __name__=='__main__':main()
