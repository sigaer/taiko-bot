"""Prepare human review coverage without changing model rows, targets or evidence."""
from taiko_bot.recommendation_pilot.cohort_models_r14 import canonical
try:
    from .render_r17 import select_detailed_cases
except ImportError:
    from render_r17 import select_detailed_cases


def prepare_material(report, catalog, authority):
    names = {int(song['id']):song.get('song_name') for song in catalog
             if type(song.get('id')) is int and song.get('song_name')}
    for intelligence in [report['latestIntelligence'], *[s['intelligence'] for s in report['snapshots']]]:
        for chart, score in intelligence['scoreIndex'].items():
            if not score.get('title') and score.get('songId') in names:
                score['title'] = names[score['songId']] + ('(里谱)' if score['course']==5 else '')
                score['titleSource'] = 'current-authoritative-song-data-exact-song-id'
    for details in report['rowDetails'].values():
        for chart, detail in details.items():
            key = ':'.join((chart.split(':')[1], chart.split(':')[3]))
            policy = authority['charts'].get(key, {}).get('policies', {}).get('cn_current_playable', {})
            detail['availabilityEvidence'] = policy
            if policy.get('eligible') is False:
                detail['availability'] = 'unavailable'
    changed = {c['canonicalChartId'] for update in report['scoreUpdates'] for c in update['changes']
        if c.get('newlyObserved') or (c.get('pbDelta') is not None and c['pbDelta'] != 0)
        or any(v['previous'] != v['current'] for v in c['crownChanges'].values())}
    history = {c['canonicalChartId'] for c in report['historicalCases']}
    choices=[]
    for mode, run in report['runs'].items():
        for model in ('M3','M2','M1','M0'):
            for row in run['models'][model]:
                chart=canonical(row); detail=report['rowDetails'][mode][chart]
                if chart in history or detail['availability']!='active':
                    continue
                context=row.get('targetContextR16', {})
                flag=context.get('personalAssessment') in ('too_high','too_low')
                structure=detail.get('technicalStructure') or {}
                structured=structure.get('status')=='available'
                personal=bool(detail.get('personalPrediction'))
                choices.append(dict(mode=mode,chart=chart,
                    selectionPriority=0 if flag else 1 if chart in changed else 2 if structured else 3 if personal else 4,
                    reason='独立个人证据目标高/低' if flag else 'PB/皇冠或首次成绩观测变化' if chart in changed
                        else '绑定的谱面结构与训练价值' if structured else '独立个人预测与群体参照' if personal else '不同六维结构与群体参考'))
    report['detailedCases']=choices
    report['detailedCases']=select_detailed_cases(report,limit=10)
    report['reviewSamplingSemantics']='target flags, meaningful PB/crown observations, bounded chart structures and independent predictions; counter-only changes do not get update priority'
    return report
