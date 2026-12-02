"""Release-level suppression across redundant and nested aggregate tables.

Only consumes aggregate artifacts; no raw identities, scores or database access.
Idempotent so the same gate can protect a live scan and an existing draft bundle.
"""
import json
from .common import SUPPRESSED, write_json


def clean_distributions(value, population):
    if isinstance(value, list):
        return [clean_distributions(v,population) for v in value]
    if not isinstance(value,dict):
        return value
    out={k:clean_distributions(v,population) for k,v in value.items()}
    if 'n' in out and isinstance(out['n'],int) and 0 < population-out['n'] < 10:
        out['n']=SUPPRESSED
    # A constant set of reported quantiles with a different mean may encode
    # tiny tails around level=1 as well as around income=0. Suppress the whole
    # distribution conservatively even if the tail might in fact exceed ten.
    ps=[out[k] for k in ('P10','P25','P50','P75','P90') if k in out]
    if len(ps)==5 and len(set(ps))==1 and out.get('mean',ps[0])!=ps[0]:
        return {'n':out.get('n',SUPPRESSED),'status':SUPPRESSED}
    return out


def finalize(folder):
    files={p.name:json.loads(p.read_text()) for p in folder.glob('r1.4-*.json')
           if p.name not in ('r1.4-decisions.json','r1.4-verification.json')}
    pop=files['r1.4-population.json']; n=pop['verified_readable_native']
    if any(isinstance(v,str) for v in pop['sources'].values()):
        # Source-specific date coverage otherwise reveals a tiny Wahlap
        # no-clock complement even when the source table itself is protected.
        pop['sources']={key:SUPPRESSED for key in pop['sources']}
    # Nested Legacy attainment counts can reveal rare intervals by subtraction.
    families={}
    for key,item in pop['legacy_thresholds'].items():
        families.setdefault(item['metric'],[]).append((key,item))
    for metric,items in families.items():
        items.sort(key=lambda pair:pair[1]['threshold'])
        suppress=set()
        # Include all remaining pairs, including gaps created by an earlier
        # suppression pass, and the positive-sample margin in the metric table.
        margin=pop.get('metrics',{}).get(metric,{}).get('n')
        for index,(ka,a) in enumerate(items):
            x=a['counts']['yes']
            if isinstance(margin,int) and isinstance(x,int) and 0<abs(margin-x)<10:
                suppress.add(ka)
            for kb,b in items[index+1:]:
                y=b['counts']['yes']
                if isinstance(x,int) and isinstance(y,int) and 0<abs(x-y)<10:
                    suppress.update((ka,kb))
        for key,item in items:
            if key in suppress:
                item['counts']={k:SUPPRESSED for k in item['counts']}
    files['r1.4-achievements.json']['legacy_population_thresholds']=pop['legacy_thresholds']
    pop['disclosure_policy']='k>=10; complementary, nested-threshold and cross-artifact suppression; no individual records'
    for name,data in files.items():
        if name=='r1.4-config.json':
            continue
        write_json(folder,name,clean_distributions(data,n))
