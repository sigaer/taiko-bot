"""Pre-registered account-held-out comparisons on coarsened, reviewed outcomes only."""
from collections import Counter
import math
from contract import PROTOCOL, POLICY_HASH, digest, check

BANDS=PROTOCOL['bands']
PREDICTORS=('stable','challenge')

def histogram(groups,field):
    result=Counter()
    for g in groups:
        for c in g['cells']:
            if c.get(field) is not None: result[c[field]]+=c['count']
    return result

def quantile(h,p):
    total=sum(h.values())
    if not total: return None
    rank=p*(total-1)
    def value_at(i):
        count=0
        for v,n in sorted(h.items()):
            count+=n
            if count>i: return v
    lo=value_at(math.floor(rank))
    return lo+(value_at(math.ceil(rank))-lo)*(rank%1)

def error_metrics(h,offset=0):
    shifted=Counter({v-offset:n for v,n in h.items()})
    absolute=Counter()
    for v,n in shifted.items(): absolute[abs(v)]+=n
    total=sum(h.values())
    return {'valid':total,'mae':sum(v*n for v,n in absolute.items())/total if total else None,
            'medianAbsoluteError':quantile(absolute,.5),'residualQuantiles':[quantile(shifted,p) for p in (.25,.5,.75)]}

def rate(groups,field):
    h=histogram(groups,field)
    n=sum(h.values())
    return {'n':n,'count':h[True],'rate':h[True]/n if n else None}

def qualified(h,g):
    valid=sum(h.values())
    return bool(g) and valid>=PROTOCOL['minValidAccountsPerModelBand'] and valid/g['sampleCount']>=PROTOCOL['minimumObservationCoverage']

def fit(h):
    if quantile(h,.25)>500 or quantile(h,.75)<-500:
        return max(-5000,min(5000,1000*round(quantile(h,.5)/1000)))
    return 0

def train(data,sha):
    pb={g['ratingBand']:g for g in data['groups'] if g['module']=='pb'}
    params={}
    for field in PREDICTORS:
        groups=[pb[b] for b in BANDS if b in pb]
        hs={b:histogram([pb[b]],field) if b in pb else Counter() for b in BANDS}
        ok={b:qualified(hs[b],pb.get(b)) for b in BANDS}
        params[field]={'pooled':fit(histogram(groups,field)) if all(ok.values()) else 0,
            'band':{b:fit(hs[b]) if ok[b] else 0 for b in BANDS},'supported':ok}
    return {'protocolSHA256':POLICY_HASH,'studyDigest':data['studyDigest'],'trainingSHA256':sha,'offsets':params,
            'observationWindow':data['observationWindow'],'source':data['provenance']['source'],'seed':0}

def offset(plan,variant,band,field):
    if variant=='M0' or band not in BANDS: return 0
    param=plan['offsets'][field]
    return param['pooled'] if variant=='M1' else param['band'][band]

def upper_delta(h,shift):
    # For |r-shift|-|r| the extrema on a quantization interval occur at its endpoints.
    if not h: return None
    return sum(max(abs(x-shift)-abs(x) for x in (v-500,v+500))*n for v,n in h.items())/sum(h.values())

def evaluate(plan,validation,variant):
    check(validation['studyDigest']==plan['studyDigest'] and validation['observationWindow']==plan['observationWindow']
          and validation['provenance']['source']==plan['source'],'incompatible validation population')
    groups={(g['module'],g['ratingBand']):g for g in validation['groups']}
    strata=[]; fairness=[]; willingness=[]; module_coverage=[]
    for band in BANDS:
        for module in ('pb','flag','specialist','crown'):
            g=groups.get((module,band))
            gs=[g] if g else []
            n=g['sampleCount'] if g else 0
            valid=g['validObservationCount'] if g else 0
            module_coverage.append(bool(n) and valid>=20 and valid/n>=.75)
            row=dict(module=module,ratingBand=band,actions=n,accounts=n,charts=g['independentChartCount'] if g else 0,
                     valid=valid,missing=n-valid,missingRate=(n-valid)/n if n else None)
            if module in ('pb','flag'):
                lower=sum(c['count'] for group in gs for c in group['cells'] if
                          c['ready'] is True and c['feedback']=='ACCEPT' and c['attempt']=='TRIED'
                          and c['valid'] and c['afterAttempt'] is True and c['reached'] is True)
                row['willingReachableLowerBound']=lower/n if n else None
                willingness.append(bool(n) and lower/n>=.5)
            if module=='pb':
                row['stableTarget']=rate(gs,'reached')
                row['challengeTarget']=rate(gs,'challengeReached')
                row['personalResidual']=error_metrics(histogram(gs,'personal'))
                for field in PREDICTORS:
                    h=histogram(gs,field); adjustment=offset(plan,variant,band,field)
                    upper=upper_delta(h,adjustment)
                    row[field]={**error_metrics(h,adjustment),'offset':adjustment,'pairedMAEDeltaUpper':upper}
                    fairness.append((qualified(h,g) and upper is not None and upper<=0,upper))
            elif module=='flag':
                row['metrics']={k:rate(gs,k) for k in ('reached','rankUp','crossed')}
            elif module=='crown':
                row['targets']={k:rate([{'cells':[c for group in gs for c in group['cells'] if c['target']==k]}],'reached')
                                for k in ('clear','full_combo','dondaful_combo')}
            else:
                row['weakMatch']=rate(gs,'weakMatch'); row['completed']=rate(gs,'completed')
                row['observationalAxes']={}
                for axis in ('stamina','speed','burst','accuracy_power','rhythm','complex'):
                    h=Counter()
                    for group in gs:
                        for c in group['cells']:
                            if c['axes'][axis] is not None: h[c['axes'][axis]]+=c['count']
                    row['observationalAxes'][axis]={'n':sum(h.values()),'median':quantile(h,.5)}
            strata.append(row)
    return {'variant':variant,'window':validation['observationWindow'],'strata':strata,
            'gates':{'objectiveCoverage':all(module_coverage),'empiricalReadyNow':all(willingness),
                     'allBandErrorsNonDegrading':all(ok for ok,_ in fairness),
                     'provenImprovement':any(u is not None and u<0 for _,u in fairness)}}
