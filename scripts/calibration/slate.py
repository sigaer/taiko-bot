"""Read-only projection of an existing R2.3 Publication and its displayed goals."""
from collections import Counter
import json
from pathlib import Path
import sqlite3
import sys
from contract import ROOT, PROTOCOL, check, digest
from experiment import offset

def capture(state,userdata,songs,player):
    sys.path[:0]=[str(ROOT),str(ROOT/'packages/taiko-application/src')]
    from taiko_bot.portfolio.viewer_read import ViewerReader
    from taiko_bot.portfolio.viewer_detail import project_evidence_detail
    from taiko_bot.portfolio.batch import BatchStore,evidence_revision
    from taiko_bot.portfolio.batch_selection import select_display
    from taiko_bot.portfolio.inputs import shelf
    reader=ViewerReader(state,userdata,songs)
    with reader.grant(player,lambda:None) as grant:
        eligible=shelf(songs)
        store=BatchStore(state,player)
        with sqlite3.connect(store.path.resolve().as_uri()+'?mode=ro',uri=True) as db:
            db.row_factory=sqlite3.Row
            row=db.execute('SELECT * FROM batches ORDER BY rowid DESC LIMIT 1').fetchone()
        check(row is not None and (row['snapshot'],row['sequence'],row['fingerprint'])==
              (grant.publication_id,grant.sequence,grant.fingerprint),'frozen Publication mismatch')
        material,state,baseline=(json.loads(row[k]) for k in ('material','state','baseline'))
        pool=material['candidatePool']
        ids=state.get('displayIds')
        if ids is None: ids=[a['actionId'] for a in select_display(pool,state)]
        by_id={a['actionId']:a for a in pool}
        revision=evidence_revision(material)
        check(material.get('evidenceRevision',revision)==revision,'evidence changed')
        details=[]
        for aid in ids:
            a=by_id[aid]
            if aid in state['invalidated'] or a['chart_id'] not in eligible: continue
            b=baseline.get(a['chart_id'],{})
            details.append(project_evidence_detail(a,dict(batchId=row['id'],sourcePublicationId=row['snapshot'],
                fingerprint=row['fingerprint'],modelVersions=material['modelVersions'],evidenceRevision=revision,
                record=b.get('record',{}) if b.get('state')=='present' else {})))
        grant.verify(player)
        return dict(source='pilot',ratingBand='unknown',publication=row['snapshot'],sequence=row['sequence'],
            catalog=material['catalogRevision'],fingerprint=row['fingerprint'],candidatePoolSHA256=digest(pool),
            filterSHA256=digest([sorted(eligible),state['invalidated'],state.get('lastShown',{})]),actions=details)

def compare(snapshot,plan,variant):
    check(snapshot['source']==plan['source'],'synthetic and pilot evidence must stay separate')
    cards=[a['card'] for a in snapshot['actions']]
    check(len(cards)==len({c['actionId'] for c in cards}),'duplicate action')
    result=[]
    for action in snapshot['actions']:
        c=action['card']
        check(action['sourcePublicationId']==snapshot['publication'] and action['fingerprint']==snapshot['fingerprint']
              and action['evidenceRevision']['catalogRevision']==snapshot['catalog'],'mixed frozen inputs')
        facts=action['facts']
        evidence={k:facts[k]['value'] if facts[k]['status']=='available' else None for k in facts}
        original={'actionId':c['actionId'],'chartId':c['chartId'],'target':c['target'],'challenge':c['challenge'],
                  'goal':c['goal'],'kind':c['kind'],'evidence':{'frozenDigest':digest(action),'revision':action['evidenceRevision'],
                  'facts':evidence,'details':action['evidenceDetails'],'rationale':action['reason']}}
        revised={**original,'evidence':dict(original['evidence'])}
        changed={}
        if c['module']=='pb' and action['modelVersion']=='R1.9.1':
            for key,field in [('stableEstimate','stable'),('challengeEstimate','challenge')]:
                prediction=evidence.get(key)
                shift=offset(plan,variant,snapshot['ratingBand'],field)
                if prediction is not None and shift:
                    changed[key]={'old':prediction,'new':prediction+shift,'offset':shift}
        if changed:
            revised['evidence']['shadowEstimates']=changed
            revised['evidence']['trainingArtifact']=plan['trainingSHA256']
            revised['actionId']=digest([original['actionId'],variant,plan['trainingSHA256'],changed])
        result.append(dict(module=c['module'],original=original,candidate=revised,
                           reason='pre-registered residual shift' if changed else 'retain frozen evidence',
                           ownerDecision='PENDING'))
    a=[act for act in snapshot['actions'] if act['card']['module'] in ('pb','flag')]
    ready=sum(x['evidenceDetails'].get('readiness')=='ready_now' for x in a)
    duplicates=len(cards)-len({(c['chartId'],c['kind'],c['target']) for c in cards})
    return {'variant':variant,'frozenInputSHA256':digest(snapshot),'rows':result,
            'quality':{'readyNow':ready,'aCount':len(a),'readyNowRate':ready/len(a) if a else None,
            'diversity':dict(Counter(c['module'] for c in cards)),'duplicateChartGoals':duplicates,
            'sharedCharts':len(cards)-len({c['chartId'] for c in cards}),
            'changedCharts':sum(r['candidate']['chartId']!=r['original']['chartId'] for r in result),
            'changedGoals':sum(r['candidate']['goal']!=r['original']['goal'] for r in result),
            'changedEvidence':sum(r['candidate']['actionId']!=r['original']['actionId'] for r in result)}}
