"""First reproducible step: all frozen PB candidates, exact mapped paths only."""
import argparse
import json
import os
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT));sys.dont_write_bytecode=True


def main():
    parser=argparse.ArgumentParser()
    for key in ('pb-report','mapping','tja-root','output'):parser.add_argument('--'+key,type=Path,required=True)
    args=parser.parse_args();out=args.output.resolve();os.umask(0o077)
    if any(out.is_relative_to(p.resolve()) for p in (ROOT,Path('/home/sigaer/taiko'),args.tja_root)):
        raise ValueError('external private output required')
    out.mkdir(mode=0o700,parents=True,exist_ok=False)
    from scripts.recommendation_pilot.evaluate_r172 import file_hash,install_readonly_guard
    install_readonly_guard(out)
    from scripts.recommendation_pilot.real_owner_review import bootstrap
    bootstrap(args.pb_report.parent/'inputs',out)
    from taiko_bot.runtime.player.center.recommendation_support.score_estimator import _chart_resolver
    from sakura_taiko_core.parser.tja_mapping import normalize_song_tja_mapping
    from taiko_bot.recommendation_pilot.rhythm_features_r19 import pipeline
    prior=json.loads(args.pb_report.read_text());rows=prior['fullCandidates'];resources=args.pb_report.parent/'inputs/songs'
    hashes={str(p):file_hash(p) for p in (args.pb_report,args.mapping)}
    config=json.loads((resources/'rating_structured_with_ids.json').read_text())
    features={(int(r['id']),int(r['level'])):r for r in config['songs'].values() if r.get('id') and r.get('level')}
    resolve=_chart_resolver(resources/'taiko_goku_onis.json',resources/'song_data.json')
    metadata={(r['song_id'],r['level']):resolve(r['song_id'],r['level'],r['title']) for r in rows}
    mapping=normalize_song_tja_mapping(json.loads(args.mapping.read_text()))
    rhythm,sources,coverage=pipeline(rows,features,metadata,mapping,args.tja_root,out)
    for source in sources.values():assert file_hash(args.tja_root/source['relativePath'])==source['sha256']
    assert all(file_hash(Path(p))==h for p,h in hashes.items())
    report=dict(schema='bot-r1.9-rhythm/1',source=dict(hashes=hashes,
        currentFingerprint=prior['source']['currentFingerprint'],tjaSources=sources),
        rhythm=rhythm,coverage=dict(rhythm=coverage))
    (out/'rhythm.json').write_text(json.dumps(report,ensure_ascii=False,separators=(',',':'))+'\n')
    print(json.dumps(coverage))


if __name__=='__main__':main()
