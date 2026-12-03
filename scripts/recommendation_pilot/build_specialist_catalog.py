"""Build/reuse structural evidence independently of any player's Publication."""
import argparse
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[2]
sys.dont_write_bytecode=True
sys.path[:0]=[str(ROOT),str(ROOT/'packages/taiko-application/src')]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for key in ('authority','songs','tja-root','output'):
        parser.add_argument('--'+key,type=Path,required=True)
    parser.add_argument('--reuse',type=Path)
    parser.add_argument('--asset-root',type=Path,help='local content-addressed catalog sources')
    args=parser.parse_args()
    from scripts.recommendation_pilot.real_owner_review import bootstrap
    bootstrap(args.songs.parent,args.output.parent)
    from taiko_bot.portfolio.bot import catalog_stamp
    from taiko_bot.portfolio.catalog_structure import build,offered_charts
    material=json.loads(args.authority.read_bytes())
    # Both the standalone official authority and its catalog-checked archival
    # projection carry the same chart-scoped policy and source page manifest.
    if 'authority' in material:
        authority=material['authority']
        official=material['source']['catalogRefresh']['officialSource']
    else:
        authority=material['charts']
        official=next(m for m in material['sourceManifest'] if m.get('source','').endswith('/api/user/all/songs'))
    songs=json.loads((args.songs/'song_data.json').read_bytes())
    revision=catalog_stamp(args.songs)
    if 'publicInputManifest' in material.get('source',{}):
        from scripts.recommendation_pilot.evaluate_r172 import file_hash
        manifest=material['source']['publicInputManifest']
        if manifest['song_data.json']['sha256']!=file_hash(args.songs/'song_data.json'):
            raise ValueError('official replay and supplied song identities differ')
    charts=list(offered_charts(authority,official,songs))
    del authority,material
    stats=build(charts,args.tja_root,args.output,revision,official,args.reuse,args.asset_root)
    print(json.dumps(stats,ensure_ascii=False))


if __name__=='__main__':
    main()
