"""Generate the v2 handoff from synthetic inputs through the production projections."""
import json
from viewer_bridge_contract import ROOT, schemas
from taiko_bot.portfolio.batch import evidence_revision
from viewer_bridge_fixtures import frozen_material
from taiko_bot.portfolio.acceptance import digest
from taiko_bot.portfolio.batch_selection import select, select_display
from taiko_bot.portfolio.inputs import action_id
from taiko_bot.portfolio.presentation import project_viewer
from taiko_bot.portfolio.viewer_contract import snapshot
from taiko_bot.portfolio.viewer_detail import project_evidence_detail
from taiko_bot.portfolio.viewer_facts import FACTS, HASH, VERSION, STATUSES, obj, enum, freeze_parser_observation

OUTPUT = ROOT/'docs/recommendation-r23'


def schema():
    _, result = schemas()
    result['title'] = 'RecommendationPortfolioAction v2'
    fields = result['properties']
    fields.update(schemaVersion={'const':2}, sourcePublicationId=fields['batchId'], fingerprint=HASH,
        evidenceRevision=obj(dict(format={'const':1}, catalogRevision={'type':'string'}, cohortRevision={'type':'string'})),
        modelVersion={'anyOf':[VERSION, {'type':'null'}]}, facts={'type':'object'})
    result['required'] = list(fields)
    for branch, (module, spec) in zip(result['allOf'], FACTS.items()):
        assert branch['if']['properties']['card']['properties']['module']['const'] == module
        facts = {}
        for key, (source, value) in spec.items():
            facts[key] = obj(dict(source={'const':source}, status=enum('available', *STATUSES), value={}))
            facts[key]['if'] = {'properties':{'status':{'const':'available'}}}
            facts[key]['then'] = {'properties':{'value':value}}
            facts[key]['else'] = {'properties':{'value':{'type':'null'}}}
        branch['then']['properties']['facts'] = obj(facts)
    return result


def examples():
    material = frozen_material()
    pool = material['candidatePool']
    record = dict(high_score=900000, clear_cnt=1, full_combo_cnt=0, dondaful_combo_cnt=0, ok_cnt=4, ng_cnt=1)
    versions = dict(pb='R1.9.1', flag='flag-fit/1', specialist='R2.0-full-catalog-complex', crown='R2.0-phase2')
    for action in pool:
        module = action['module']
        raw = action['evidence']['details']
        if module == 'pb':
            action['kind'] = 'stable_pb'
            raw.update(referenceRollIPS=20, challengeModel='V2', models={'V1':dict(stable=913200,pb=926000,support='strong'),'V2':dict(pb=922500)},
                cohortSource='local-userdata', cohort=dict(playerCount=36, ESS=31.5, quality='strong',
                q25=898000,q50=915000,q75=931000), stableSource='V1', challengeB4=dict(readiness='reasonable_stretch'))
        elif module == 'flag':
            action.update(kind='flag_ziya',status='粉雅，当前 900000 分',goal='取得紫雅',lifecycle=dict(field='best_score_rank',threshold=7))
            raw.update(rollSpeedIPS=20, observedRank=6,targetRank=7,flagChallengeFit=dict(band='Growth',peakLoad=1.01,localLoad=.95,completedCount=8,overallLoad=.92))
            action['evidence']['b4']['action'] = dict(sourceHash='d'*64)
        elif module == 'specialist':
            action.update(kind='train_complex',target=None,lifecycle={})
            raw.update(model='full-catalog-v2',sourceHash='e'*64,
                       fit=dict(source='direct',stage='进阶',trainingMode='突破',load=.98,demand=8.2,actual=8.0,mixedCoverage=.42))
            freeze_parser_observation(action, dict(id=action['chart_id'],sourceHash='e'*64,
                timing=dict(notes=570,sourceHash='e'*64,timingChanges=[{'type':'BPMCHANGE'}]),
                burst=dict(count=8,sourceHash='e'*64)))
        else:
            action.update(kind='full_combo',target=None,lifecycle=dict(field='full_combo_cnt',threshold=1))
            raw['core'] = dict(kind='full_combo',gap='1 不可',index=.84)
            action['evidence']['b4'] = {}
        action['reason'] = {
            'pb': '稳定估计高于当前 PB，冻结的稳定目标比当前成绩高 10,000 分。',
            'flag': '个人成绩距离下一档官方分数线 10,000 分。',
            'specialist': '复合是当前弱项，混色区段占有效演奏时长的 42%。',
            'crown': '已通关，成绩记录中有一次不可，下一项目标是全连。'
        }[module]
        action['evidence']['summary'] = {
            'pb': 'V1 提供稳定估计，挑战目标另有 V2 预测与可达性检查。',
            'flag': '同档完成记录和局部负荷支持当前难度适配。',
            'specialist': '训练建议来自 V2 需求与个人能力的比较。',
            'crown': 'Core 根据本谱成绩记录评估皇冠目标。'
        }[module]
        action['actionId'] = action_id(action)
    actions = select_display(pool,dict(index=0,assignedIds=[],invalidated=[],activeIds=[a['actionId'] for a in select(pool,set())]))
    batch = dict(batchId='d'*32,sourcePublicationId='a'*32,sourceSequence=24,fingerprint=digest({'synthetic':True}),
        generatedAt='2026-12-01T00:00:00+00:00',catalogRevision=material['catalogRevision'],
        cohortRevision=material['cohortRevision'],modelVersions=versions,record=record,displayActions=actions)
    batch['evidenceRevision'] = evidence_revision(material)
    return snapshot(project_viewer(batch)), [project_evidence_detail(action,batch) for action in actions]


if __name__ == '__main__':
    sheet, actions = examples()
    OUTPUT.mkdir(exist_ok=True)
    for name,value in [('recommendation-portfolio-action-v2.schema',schema()),('snapshot.example',sheet),
                       *((m+'.example',next(a for a in actions if a['card']['module']==m)) for m in FACTS)]:
        (OUTPUT/(name+'.json')).write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
