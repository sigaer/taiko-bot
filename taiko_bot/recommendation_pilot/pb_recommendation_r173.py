"""Independent PB-improvement experiment; existing M0/M1/M2/M3 stay untouched."""
from copy import deepcopy
from math import isfinite
from .actionability import evaluate, target_hash, compose_priority

VERSION = 'bot-r1.7.3-pb-recommendation/1'


def number(value):
    return type(value) in (int,float) and isfinite(value)


def position(score, distribution):
    q = [distribution.get(k) for k in ('q25','q50','q75')]
    if not number(score) or not all(number(v) for v in q) or q != sorted(q): return 'unknown'
    return 'below_q25' if score<q[0] else 'above_q75' if score>q[2] else 'at_q50' if score==q[1] else 'q25_to_q50' if score<q[1] else 'q50_to_q75'


def cohort_context(row, evidence, *, strong_ess=30):
    evidence=evidence or {}; d=evidence.get('distribution') or {}
    n, ess=d.get('distinctPlayerCount'),d.get('effectiveSampleSize')
    usable=(evidence.get('allowedUses',{}).get('ranking') is True
            and type(n) is int and n>=5 and number(ess) and 3<=ess<=n+1e-8)
    # Experimental evidence tiers, not confidence levels. Only a stronger tier
    # can affect ranking; small samples stay visible without a ranking bonus.
    grade='stronger_reference' if usable and ess>=strong_ess else 'limited_reference' if usable else 'unavailable'
    pred=row['prediction']
    return dict(source=evidence.get('sourceSelection',{}).get('selectedSource'),
        grade=grade, playerCount=n, effectiveSampleSize=ess,
        q25=d.get('q25'),q50=d.get('q50'),q75=d.get('q75'),
        currentPBPosition=position(row['currentPB'],d),
        stableEstimatePosition=position(pred.get('stableScoreEstimate'),d),
        predictedPBPosition=position(pred.get('predictedPB'),d),
        thresholdPolicy=f'experimental-ESS-{strong_ess}-ranking-reference',
        successProbability=None, sourcesMerged=False)


def target_action(row, target, kind, as_of):
    prediction=row['prediction']; evidence=prediction.get('evidence')
    if (prediction.get('status')!='available' or not evidence or type(target) is not int
            or target<=row['currentPB']):return None
    action=dict(evidence['scope'],intent='score_improvement',subtype='score_target',
        horizon='near_term',target_score=target)
    action['targetHash']=target_hash(action)
    return dict(kind=kind,targetScore=target,gain=target-row['currentPB'],action=action,
        actionability=evaluate(action,evidence,as_of=as_of))


def prepare(row, cohort, as_of):
    value=deepcopy(row); p=value['prediction']
    value['cohort']=cohort_context(value,cohort)
    value['dailyAction']=target_action(value,p.get('stableScoreEstimate'),'stable',as_of)
    value['challengeAction']=target_action(value,p.get('predictedPB'),'pb_challenge',as_of)
    value['reasonCodes']=list(p.get('reasonCodes',[]))
    if p.get('status')=='available' and not any(number(p.get(k)) and p[k]>0 for k in ('stableGain','pbGain')):
        value['reasonCodes'].append('no_predicted_pb_headroom')
    return value


def supported(action):
    return action and action['actionability']['readiness'] in ('ready_now','reasonable_stretch')


def choose(row, model):
    actions=([row['dailyAction'],row['challengeAction']] if model in ('M2','M3')
             else [row['challengeAction'],row['dailyAction']])
    return next((a for a in actions if supported(a)),None)


def rank_key(row, model, *, strong_ess=30):
    p=row['prediction']; action=row['selectedAction']; ref=row['cohort']
    # Ordered, reviewable criteria. No weighted sum and no ESS-success mapping.
    ready=action['actionability']['readiness']=='ready_now'
    reliability_band=0 if p['reliability']>=.8 else 1
    sample_band=0 if min(p['stableNeighborCount'] or 0,p['pbNeighborCount'] or 0)>=6 else 1
    technical=row.get('technical') or {}
    fit=row.get('sixDimensionMatch') or {}
    # Structural notes alone never establish personal technical mismatch.
    tech_caution=(model=='M3' and technical.get('verifiedPersonalMismatch') is True)
    fit_caution=fit.get('band')=='over-demand' if model=='M3' else False
    reference_caution=0
    if model!='M0' and number(ref.get('effectiveSampleSize')) and ref['effectiveSampleSize']>=strong_ess and ref['grade']!='unavailable':
        target_pos=ref['stableEstimatePosition'] if action['kind']=='stable' else ref['predictedPBPosition']
        if ref['currentPBPosition']=='below_q25' and target_pos=='above_q75':reference_caution=2
        elif target_pos=='above_q75':reference_caution=1
    gain=p.get('stableGain') if model in ('M2','M3') and number(p.get('stableGain')) and p['stableGain']>0 else action['gain']
    return (int(tech_caution),int(not ready),reliability_band,sample_band,int(fit_caution),
            reference_caution,-int(gain//5000),-int(action['gain']//1000),row['canonicalChartId'])


def run_pb_models(rows, *, limit=20, strong_ess=30):
    """Full-pool scoring before display; daily/challenge remain separate actions."""
    if type(limit) is not int or limit<0:raise ValueError('Nonnegative integer limit required')
    models,audits={},{}
    for model in ('M0','M1','M2','M3'):
        pool=[]
        for source in rows:
            action=choose(source,model)
            if not action:continue
            row=deepcopy(source);row['selectedAction']=deepcopy(action)
            row['action']=action['action'];row['actionability']=action['actionability']
            row['familyId']=source['prediction'].get('familyId') or 'song:'+str(row['song_id'])
            # Unknown technical prerequisites cannot be fabricated into a veto.
            if model=='M3' and (row.get('technical') or {}).get('verifiedPersonalMismatch') is True:continue
            row['rankKey']=list(rank_key(row,model,strong_ess=strong_ess))
            row['rankingEvidence']=dict(readiness=action['actionability']['readiness'],
                reliabilityBand='at_least_0.8' if row['prediction']['reliability']>=.8 else '0.6_to_0.8',
                stableGain=row['prediction'].get('stableGain'),pbGain=row['prediction'].get('pbGain'),
                sixDimensionCaution=bool(row['rankKey'][4]),
                cohortCaution=row['rankKey'][5],
                interpretation='Group-outlier caution is not personal inability; no weighted total score')
            pool.append(row)
        pool.sort(key=lambda row:row['rankKey'])
        # Prefer distinct song families; don't inflate display with duplicate versions.
        chosen=[];families=set()
        for row in pool:
            if len(chosen)>=limit:break
            if row['familyId'] in families:continue
            families.add(row['familyId']);chosen.append(row)
            if len(chosen)>=limit:break
        priority=compose_priority(chosen,limit=limit)
        a={r['canonicalChartId'] for r in priority}
        for rank,row in enumerate(chosen,1):
            row.update(rank=rank,group='A' if row['canonicalChartId'] in a else 'B',model=model+' + PB')
        models[model]=chosen
        audits[model]=dict(eligibleCandidates=len(pool),fullPoolOrder=[r['canonicalChartId'] for r in pool],
            displayed=len(chosen),priorityActions=len(priority),
            readyNowActions=sum(r['actionability']['readiness']=='ready_now' for r in priority),
            rankingPolicy='lexicographic-readiness-reliability-neighbors-match-reference-gain/1',
            strongEssThreshold=strong_ess)
    baseline=[r['canonicalChartId'] for r in models['M0']]
    for model,items in models.items():
        ids=[r['canonicalChartId'] for r in items]
        audits[model].update(added=[c for c in ids if c not in baseline],removed=[c for c in baseline if c not in ids],
            rankChanged=sum(c in baseline and baseline.index(c)!=i for i,c in enumerate(ids)))
    return dict(version=VERSION,models=models,audit=audits)


def render_pb(rows):
    """Plain-text Bot-compatible delivery, independent of existing commands."""
    lines=['个人 PB 提升推荐（实验，非成功保证）']
    for row in rows:
        action=row['selectedAction'];p=row['prediction']
        lines.append(f"{row['rank']}. {row['title']} · course {row['level']} ★{row['star']}\n"
            f"PB {row['currentPB']:,} → {'稳定目标' if action['kind']=='stable' else 'PB挑战'} {action['targetScore']:,}（+{action['gain']:,}）\n"
            f"{row['group']} / {action['actionability']['readiness']}；Core可靠性 {p['reliability']:.1%}（非成功率）\n"
            f"独立预测有正向提升空间；群体偏离提示 {row['rankingEvidence']['cohortCaution']}（不等于个人目标不可达）。\n{row['viewerUrl']}")
    return '\n\n'.join(lines)
