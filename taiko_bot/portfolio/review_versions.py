"""Append-only round history and verdict inheritance for a single frozen Publication."""
from .acceptance import STATUSES, digest, metrics, review_rows
from .phase2_contract import RoundOneAction


def content(card,goal):
    return [{k:card[k] for k in ('chart_id','title','course','stars')},
            {k:v for k,v in goal.items() if k!='rank'}]


def version_for(display_key, card, goal):
    return digest(['portfolio-action-v2',display_key,content(card,goal)])


def actions_by_key(bundle):
    by_index={(r['module'],r['chart_id']):r['id'] for r in review_rows(bundle)}
    return {by_index[g['module'],c['chart_id']]:(c,g) for c in bundle['cards'] for g in c['goals']}


def original_feedback(archive,receipt):
    if digest(archive)!=receipt['portfolioDigest']:
        raise ValueError('Owner receipt belongs to a different original portfolio')
    by_id=actions_by_key(archive)
    if set(by_id)!=set(receipt['records']):
        raise ValueError('incomplete original review receipt')
    result={}
    for key,(card,g) in by_id.items():
        verdict=receipt['records'][key]
        if verdict['status'] not in (*STATUSES,'REVIEWED_NON_ACCEPT'):
            raise ValueError('unknown historical decision')
        if g['module'] in ('pb','flag') and verdict['status']!='ACCEPT':
            raise ValueError('frozen goals require explicit Owner acceptance')
        result.setdefault(card['chart_id'],[]).append(RoundOneAction(
            g['module'],g['kind'],verdict['status'],g,verdict['note']))
    return {cid:tuple(rows) for cid,rows in result.items()}


def version_portfolio(archive, bundle, receipt):
    original_feedback(archive,receipt)
    if any(archive[k]!=bundle[k] for k in ('principal','publication','fingerprint','catalog_revision')):
        raise ValueError('cannot inherit decisions across input revisions')
    old=actions_by_key(archive)
    old_chart={(g['module'],c['chart_id']):k for k,(c,g) in old.items()}
    active={}
    versions={}
    for key,(card,goal) in actions_by_key(bundle).items():
        previous=old_chart.get((goal['module'],card['chart_id']))
        unchanged=previous==key and content(*old[key])==content(card,goal)
        current=key if unchanged else version_for(key,card,goal)
        previous_status=receipt['records'][key]['status'] if unchanged else None
        if previous_status=='REVIEWED_NON_ACCEPT':
            raise ValueError('unresolved historical review cannot be reopened as a new decision')
        if previous_status in ('ACCEPT','ADJUST','REJECT'):
            status,origin=previous_status,'inherited'
        else:
            status,origin='PENDING','round2'
        versions[key]=dict(id=current,content=digest(content(card,goal)),previous=previous,
                           source=origin,initialStatus=status)
        active[current]=status
    bundle['reviewVersions']=versions
    current_rows=review_rows(bundle)
    active_metrics=metrics(current_rows,active)
    round2_ids={v['id'] for v in versions.values() if v['source']=='round2'}
    new_rows=[r for r in current_rows if r['id'] in round2_ids]
    r1={}
    for group,names in [('A',('pb','flag')),('B',('specialist','crown'))]:
        statuses=[receipt['records'][k]['status'] for k,(_,g) in old.items() if g['module'] in names]
        reviewed=len(statuses)-statuses.count('PENDING')
        accepted=statuses.count('ACCEPT')
        r1[group]=dict(accepted=accepted,reviewed=reviewed,rate=accepted/reviewed if reviewed else None,
            statuses={s:statuses.count(s) for s in (*STATUSES,'REVIEWED_NON_ACCEPT') if s in statuses})
        if (accepted,reviewed)!=tuple(receipt['reportedGroups'][group]):
            raise ValueError('row-level decisions contradict Owner group result')
    return dict(round1=r1,round2=dict(newActions=len(new_rows),reviewed=0,accepted=0,rate=None),
                active=active_metrics,versions=versions,history=receipt)
