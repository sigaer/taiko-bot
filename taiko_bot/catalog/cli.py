"""Explicit build/activation commands. Deployment never runs these implicitly."""
import argparse
import hashlib
import json
import math
from pathlib import Path
from .builder import build
from .storage import install, activate
from .wahlap import validate_pages

def load(path):
    path=Path(path);body=path.read_bytes()
    return json.loads(body),{'name':path.name,'sha256':hashlib.sha256(body).hexdigest(),'bytes':len(body),'role':'metadata-only'}

def model_inputs(rating, scoreline):
    def key(row):
        try: return int(row['id']),int(row['level'])
        except (KeyError,ValueError,TypeError): return None
    def positive(value):
        try: return not isinstance(value,bool) and math.isfinite(float(value)) and float(value)>0
        except (TypeError,ValueError): return False
    songs=rating.get('songs',{}) if isinstance(rating,dict) else {}
    rows=list(songs.values()) if isinstance(songs,dict) else songs if isinstance(songs,list) else []
    scoreline=scoreline if isinstance(scoreline,list) else []
    ordinary={key(row) for row in rows
        if isinstance(row,dict) and positive(row.get('score')) and positive(row.get('combo'))}
    targets={key(row) for row in scoreline if isinstance(row,dict) and positive(row.get('initial_points'))}
    ordinary.discard(None); targets.discard(None)
    return {'ordinary':ordinary,'target':ordinary & targets}

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--pages',required=True,help='Private frozen official pages JSON, including query/status/hash/time')
    parser.add_argument('--metadata',required=True)
    parser.add_argument('--rating',required=True)
    parser.add_argument('--scoreline',required=True)
    parser.add_argument('--coverage',required=True)
    parser.add_argument('--aliases',required=True)
    parser.add_argument('--position-reference',help='Optional non-authoritative category order reference')
    parser.add_argument('--output',required=True,help='Owned catalog root; no implicit runtime default')
    parser.add_argument('--activate',action='store_true')
    args=parser.parse_args()
    pages,_=load(args.pages);authority=validate_pages(pages)
    metadata,meta_manifest=load(args.metadata);rating,rating_manifest=load(args.rating)
    scoreline,score_manifest=load(args.scoreline)
    try:coverage,coverage_manifest=load(args.coverage)
    except (OSError,ValueError):coverage,coverage_manifest={},{'name':'coverage','status':'UNAVAILABLE','role':'analysis-only'}
    aliases,alias_manifest=load(args.aliases)
    position_reference=None;position_manifest=[]
    if args.position_reference:
        try:
            position_reference,record=load(args.position_reference);position_manifest.append(record)
        except (OSError,ValueError):position_manifest.append({'name':'position-reference','status':'UNAVAILABLE','role':'reference-order-only'})
    from .provenance import builder_identity
    from .storage import previous_snapshot
    previous=previous_snapshot(args.output)
    snapshot=build(authority,metadata,previous=previous,model_keys=model_inputs(rating,scoreline),coverage=coverage,
        builder_identity=builder_identity(),position_reference=position_reference,search_aliases=aliases,source_manifest=[meta_manifest,rating_manifest,score_manifest,coverage_manifest,alias_manifest,*position_manifest])
    manifest=install(args.output,snapshot)
    if args.activate: activate(args.output,manifest['catalogRevision'])
    print(json.dumps(manifest))

if __name__=='__main__': main()
