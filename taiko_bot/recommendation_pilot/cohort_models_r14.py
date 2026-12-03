"""R1.4 experiments with independent cohort and personal evidence gates."""
from collections import Counter
from copy import deepcopy
from math import isfinite

from .actionability import compose_priority, evaluate, target_hash
from .review_adapter_r12 import digest


def canonical(row):
    song,course=row.get('song_id'),row.get('level')
    return f'song:{song}:course:{course}' if type(song) is int and song>0 and type(course) is int and 1<=course<=5 else None


def _number(v):
    return type(v) in (int,float) and isfinite(v)


def _reference(row,evidence,use):
    if not isinstance(evidence,dict) or evidence.get('status')!='available': return None
    if not evidence.get('allowedUses',{}).get(use): return None
    ref=evidence.get('distribution')
    if not isinstance(ref,dict) or ref.get('canonicalChartId')!=canonical(row): return None
    values=[ref.get(k) for k in ('q25','q50','q75')]
    if not all(_number(v) and v>=0 for v in values) or values!=sorted(values): return None
    return ref


def _assessment(row,ref):
    target,pb=row.get('target_score'),row.get('score')
    if row.get('target_key') in ('full_combo','dondaful'):
        return dict(status='unavailable',reason='score_distribution_cannot_assess_crown')
    if not _number(target): return dict(status='unavailable',reason='numeric_target_missing')
    return dict(status='reference_only',targetScore=target,
        currentPB=pb,position='above_q75' if target>ref['q75'] else 'below_q25' if target<ref['q25'] else 'within_iqr',
        targetAchieved=_number(pb) and pb>=target,
        personalReachability='unknown',successProbability=None)


def _calibrate(row,ref,context,as_of,provenance):
    """Optional practice step needs a freshly validated personal B4 score action.

    Formal target and all M0 fields stay intact. Q75 can only lower an already
    supported daily milestone above PB; it never replaces the personal model.
    """
    if not isinstance(context,dict) or context.get('candidateSha256')!=digest(row): return None
    action=context.get('action',{});evidence=context.get('evidence',{})
    if not isinstance(action,dict) or not isinstance(evidence,dict): return None
    scope=action
    if scope.get('intent')!='score_improvement' or scope.get('subtype')!='score_target':return None
    if scope.get('canonicalChartId')!=canonical(row) or action.get('target_score')!=row.get('target_score'):return None
    if any(not provenance.get(k) or action.get(k)!=provenance[k]
           for k in ('canonicalChartId','catalogRevision','chartRevision','sourceHash')):return None
    estimate=evidence.get('estimate',{})
    if not isinstance(estimate,dict) or estimate.get('currentBestScore')!=row.get('score'):return None
    pb,target,stable=row.get('score'),row.get('target_score'),estimate.get('stableScore')
    if not all(_number(v) for v in (pb,target,stable)) or target<=pb:return None
    if evaluate(action,evidence,as_of=as_of)['readiness']=='not_actionable':return None
    step=int(min(target,stable,ref['q75']))
    if not pb<step<target:return None
    new_action=dict(action,target_score=step);new_action['targetHash']=target_hash(new_action)
    evaluation=evaluate(new_action,evidence,as_of=as_of)
    if evaluation['readiness']=='not_actionable':return None
    return dict(suggestedTargetScore=step,practiceGap=step-pb,originalTargetScore=target,
                action=new_action,actionability=evaluation,
                semantics='personal-evidence-bounded-practice-step-not-forecast')


def run_cohort_models(rows,*,evidence_by_chart=None,r13_rows=None,personal_contexts=None,
                      technical_by_chart=None,as_of):
    baseline=deepcopy(list(rows));evidence_by_chart=evidence_by_chart or {}
    personal_contexts=personal_contexts or {};technical_by_chart=technical_by_chart or {}
    # M3 preserves the independent R1.3 technical decisions. Missing Cohort alone
    # cannot undo them, and cannot alter the frozen M0 or R1.3 comparison.
    r13=deepcopy(baseline if r13_rows is None else r13_rows)
    models=dict(M0=deepcopy(baseline),R13=deepcopy(r13),M1=deepcopy(baseline),M2=deepcopy(baseline),M3=deepcopy(r13))
    audit={name:dict(participatingCharts=[],targetAssessmentCharts=[],rankChanged=0,targetsChanged=0,priority=[]) for name in ('M1','M2','M3')}
    for name in ('M1','M2','M3'):
        output=models[name];counts=Counter(canonical(r) for r in output);groups={};original_order=[canonical(r) for r in output]
        for index,row in enumerate(output):
            chart=canonical(row);ev=evidence_by_chart.get(chart)
            if chart is None or counts[chart]!=1:continue
            use='targetCalibration' if name=='M2' else 'ranking'
            ref=_reference(row,ev,use)
            if ref is None:continue
            # No crown inferences from score quantiles, even when ordinary score
            # description for this chart is valid.
            if row.get('target_key') in ('full_combo','dondaful'):continue
            if name=='M2' and not _number(row.get('target_score')):continue
            row['cohortR14']=deepcopy(ev)
            row['cohortTargetAssessment']=_assessment(row,ref)
            audit[name]['participatingCharts'].append(chart)
            if row['cohortTargetAssessment']['status']=='reference_only':
                audit[name]['targetAssessmentCharts'].append(chart)
            if name in ('M2','M3'):
                calibrated=_calibrate(row if 'cohortR14' not in row else
                    {k:v for k,v in row.items() if k not in ('cohortR14','cohortTargetAssessment')},
                    ref,personal_contexts.get(chart),as_of,ev.get('provenance',{}))
                if calibrated:
                    row['cohortPracticeTarget']=calibrated
                    row.update(action=deepcopy(calibrated['action']),actionability=deepcopy(calibrated['actionability']),
                               familyId=personal_contexts[chart].get('familyId'))
                    audit[name]['targetsChanged']+=1
            if name!='M2':
                group=(row.get('is_in_strict_range'),row.get('is_unplayed'),row.get('target_key'))
                groups.setdefault(group,[]).append(index)
        def rank(index):
            row=output[index];assessment=row['cohortTargetAssessment'];tech=technical_by_chart.get(canonical(row),{})
            # Technical veto is evidence from existing R1.3, never a BPM guess.
            technical_limit=(name=='M3' and any(tech.get(key,{}).get('status')=='unsupported'
                for key in ('prerequisites','skillStimulus','difficultyFit')))
            band={'within_iqr':0,'below_q25':1,'above_q75':2}.get(assessment.get('position'),1)
            return (int(technical_limit),int(assessment.get('targetAchieved',False)),band,index)
        for indices in groups.values():
            moving=[output[i] for i in sorted(indices,key=rank)]
            for i,row in zip(indices,moving):output[i]=row
        audit[name]['rankChanged']=sum(canonical(r)!=c for r,c in zip(output,original_order))
        audit[name]['priority']=compose_priority(output,limit=20)
    return dict(version='bot-r1.4-models/1',models=models,audit=audit)
