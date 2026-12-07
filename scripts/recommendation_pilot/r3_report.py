"""Reduce paired replay outputs to publishable counts, excluding account and Publication identifiers."""
import argparse
from collections import Counter
from pathlib import Path
import json
from itertools import product
from math import ceil
from random import Random

ARMS = tuple(f'R3-M{i}' for i in range(4))
MODULES = ('pb','flag','specialist','crown')


def reduce(directory):
    arms = {arm:{p.stem:json.loads(p.read_bytes()) for p in (directory/arm).glob('*.json')} for arm in ARMS}
    labels = set(arms['R3-M0'])
    if not labels or any(set(rows)!=labels for rows in arms.values()):
        raise ValueError('incomplete paired arms')
    out = {}
    for label in sorted(labels):
        cases = [arms[a][label] for a in ARMS]
        if len({tuple(c[k] for k in ('fingerprint','decision','catalog')) for c in cases})!=1:
            raise ValueError('paired inputs differ')
        out[label]={}
        for arm, case in zip(ARMS,cases):
            out[label][arm] = {k:case[k] for k in ('portrait','modules','diagnostics','readyInA','active','repeatFamilies','checked')}
            # Scores and gaps in the shared report are distributions without song identities.
            for metrics in out[label][arm]['modules'].values():
                for field in ('targets','gains'):
                    if field in metrics:
                        values=sorted(metrics[field])
                        metrics[field] = ({k:values[max(0,ceil(len(values)*q)-1)]
                                           for k,q in [('min',0),('p25',.25),('p50',.5),('p75',.75),('max',1)]}
                                          if values else {})
        base, candidate = cases[0]['examples'],cases[3]['examples']
        key=lambda a:(a['family'],a['module'],a['kind'],a['target'])
        old, new = set(map(key,base)),set(map(key,candidate))
        for name, rows, previous in [('removed',base,new),('added',candidate,old)]:
            out[label]['R3-M3'][name]=dict(Counter(a['module']+'/'+a['kind'] for a in rows if key(a) not in previous))
    return out


def coverage(samples):
    result={}
    for group in ('完全新','初级','低活跃','成长','成熟','高阶'):
        rows=[v for label,v in samples.items() if label.startswith(group)]
        if not rows:
            continue
        group_result={}
        for module in MODULES:
            pre=[int(c['R3-M0']['modules'][module]['personal']>0) for c in rows]
            post=[int(c['R3-M3']['modules'][module]['personal']>0) for c in rows]
            delta=[b-a for a,b in zip(pre,post)]
            # Exact enumeration of the account-level paired bootstrap for the small fixed strata.
            rng=Random(20261206)
            draws=(product(delta, repeat=len(rows)) if len(rows)<=5 else
                   (rng.choices(delta,k=len(rows)) for _ in range(10000)))
            boot=sorted(sum(sample)/len(rows) for sample in draws)
            group_result[module]=dict(n=len(rows), before=sum(pre), after=sum(post),
                                      differencePP=100*sum(delta)/len(rows),
                                      pairedBootstrap95PP=[100*boot[ceil(q*len(boot))-1] for q in (.025,.975)])
        result[group]=group_result
    return result


def table(samples):
    lines=['|画像|快照数|有练习 M0→M3|PB 个性化|FLAG 个性化|专项个性化|皇冠个性化|',
           '|---|---:|---:|---:|---:|---:|---:|']
    for group in ('完全新','初级','低活跃','成长','成熟','高阶'):
        rows=[v for label,v in samples.items() if label.startswith(group)]
        if not rows:
            continue
        def pair(metric):
            return ' → '.join(f'{sum(metric(c[a]) for c in rows)}/{len(rows)}' for a in ('R3-M0','R3-M3'))
        cells=[group,str(len(rows)),pair(lambda d:any(m['shown'] for m in d['modules'].values()))]
        cells += [pair(lambda d:d['modules'][module]['personal']>0) for module in MODULES]
        lines.append('| '+' | '.join(cells)+' |')
    return '\n'.join(lines)


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('targeted',type=Path)
    cli.add_argument('holdout',type=Path)
    cli.add_argument('output',type=Path)
    cli.add_argument('--later',type=Path)
    args=cli.parse_args()
    results={k:reduce(getattr(args,k)) for k in ('targeted','holdout')}
    if args.later and any((args.later/'R3-M0').glob('*.json')):
        results['later']=reduce(args.later)
    document=dict(results,coverage={k:coverage(cases) for k,cases in results.items()})
    args.output.write_text(json.dumps(document,ensure_ascii=False,indent=2)+'\n')
    for key, cases in results.items():
        print(key, table(cases), sep='\n')
