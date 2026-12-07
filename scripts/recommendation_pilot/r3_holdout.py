"""Pin the confirmatory player split using only inclusion metadata and Gate 1's portrait rules."""
import argparse
from base64 import urlsafe_b64decode
from hashlib import sha256
import json
from pathlib import Path
import sys


def ordered_id(seed, identity):
    return sha256((seed+identity).encode()).digest()


def reviewed_dimension_players(userdata):
    directories = (path for path in userdata.iterdir() if path.is_dir() and path.name.isdecimal())
    selected = set()
    for directory in sorted(directories, key=lambda p:ordered_id('dim-rec-1:',p.name)):
        for path in sorted(directory.glob('data_*.json')):
            payload = json.loads(path.read_bytes())
            if payload.get('_meta',{}).get('full') and payload.get('songs'):
                selected.add(directory.name)
                break
        if len(selected)==48:
            return selected
    raise ValueError('missing original dimension review cohort')


def pin(gate1, development, output):
    sys.path.insert(0,str(gate1))
    from population import base, bucket, epoch, load, profile, state, ud
    from taiko_store.publication import PublicationError

    def read(path):
        return json.loads(path.read_bytes())

    excluded = set(read(gate1/'private-sample.json'))
    for manifest in (gate1/'private-cases.json',development):
        excluded.update(r[0] for r in read(manifest).values())
    excluded.update(reviewed_dimension_players(ud))
    for path in state.glob('player-*.sqlite3'):
        token=path.stem.removeprefix('player-')
        excluded.add(urlsafe_b64decode(token+'='*(-len(token)%4)).decode())
    selected={}
    eligible=(d for d in base.iterdir() if d.name.isdecimal() and d.name not in excluded)
    for directory in sorted(eligible,key=lambda p:ordered_id('r3-confirmatory-holdout-v2:',p.name)):
        if not (directory/'committed.json').is_file():
            continue
        try:
            commit, current, observed_at=load(directory.name)
        except (FileNotFoundError,PublicationError):
            continue
        if observed_at>epoch.timestamp():
            continue
        portrait=profile(current)
        group=bucket(portrait)
        if group in selected or not 0<portrait['rows']<=(1300 if group=='高阶' else 240):
            continue
        selected[group]=[directory.name,commit,portrait]
        if len(selected)==5:
            break
    with output.open('x',encoding='utf-8') as stream:
        json.dump(selected,stream,ensure_ascii=False)


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    for name in ('gate1','development','output'):
        cli.add_argument(name,type=Path)
    args=cli.parse_args()
    pin(args.gate1,args.development,args.output)
