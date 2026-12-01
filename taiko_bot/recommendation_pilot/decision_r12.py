"""Independent R1.2 signals and ordered vetoes; unchanged M0 production baseline.

Exact scoped Owner feedback can suppress an action, never manufacture readiness.
Only the existing type-specific evaluator can establish Ready-Now/Stretch.
"""
from copy import deepcopy
from datetime import datetime, timedelta
from math import isfinite

from .review_adapter_r12 import digest
from .training_value import evaluate_training, SCOPE_KEYS
from .cohort_evidence_r12 import evaluate_cohort

MODELS = ('M0', 'R1.2-A', 'R1.2-B', 'R1.2-C')


def _signal(status='unknown', reason='EVIDENCE_MISSING', refs=(), **values):
    return dict(status=status, reasonCodes=[reason], evidenceRefs=list(refs), **values)


def _number(v):
    return type(v) in (int,float) and isfinite(v) and v>=0


def bound_context(row, context, as_of):
    if not isinstance(context,dict) or context.get('candidateSha256')!=digest(row):
        return {}
    # Untrusted JSON bundles must abstain per row, not crash the Bot request.
    for key in ('scope','feedback','identity','crown','action','evidence','chartIdentity',
                'cohortArguments','structure','chartBinding','dimensionProgress'):
        if key in context and not isinstance(context[key],dict):
            return {}
    feedback=context.get('feedback',{})
    for key in ('scope','training_value','technical_mismatch','target_assessment',
                'interest','recent_repetition'):
        if key in feedback and not isinstance(feedback[key],dict):
            return {}
    if feedback and not isinstance(feedback.get('evidenceRef'),str):
        return {}
    alternatives=feedback.get('training_value',{}).get('suggestedDimensions',[])
    if not isinstance(alternatives,list) or any(not isinstance(v,str) for v in alternatives):
        return {}
    for container,key in ((context.get('action',{}),'target'),(context.get('evidence',{}),'estimate')):
        if key in container and not isinstance(container[key],dict):
            return {}
    if set(context.get('cohortArguments',{}))-{'artifact','binding','rating_position','catalog_revision','contract'}:
        return {}
    scope, feedback = context.get('scope',{}), context.get('feedback',{})
    if not isinstance(scope,dict) or any(not isinstance(scope.get(k),str) or not scope[k] for k in SCOPE_KEYS):
        return {}
    identity=context.get('identity',{})
    if (identity.get('songId')!=row.get('song_id') or identity.get('level')!=row.get('level')
            or identity.get('canonicalChartId')!=scope['canonicalChartId']):
        return {}
    if context.get('chartIdentity') and context['chartIdentity'].get('canonicalChartId')!=scope['canonicalChartId']:
        return {}
    if context.get('currentPB')!=row.get('score') or context.get('targetScore')!=row.get('target_score'):
        return {}
    if feedback:
        if any(scope[k]!=feedback.get('scope',{}).get(k) for k in SCOPE_KEYS):
            return {}
        try:
            known=datetime.fromisoformat(feedback['knownAt'])
            if not known.tzinfo or not as_of.tzinfo or not timedelta(0)<=as_of-known<=timedelta(days=30):
                return {}
        except (ValueError,TypeError,KeyError,AttributeError):
            return {}
    return context


def _completed(row, context):
    pb,target=row.get('score'),row.get('target_score')
    if _number(pb) and _number(target) and target>0 and pb>=target:
        return True
    crown=context.get('crown',{})
    def count(k):
        return type(crown.get(k)) is int and crown[k]>0
    key=row.get('target_key')
    return (key in ('full_combo','fc') and (count('full_combo_cnt') or count('dondaful_combo_cnt'))
            or key in ('dondaful','df') and count('dondaful_combo_cnt'))


def _base_evaluation(row, context, as_of):
    from .actionability import evaluate
    action=context.get('action',{})
    evidence=context.get('evidence',{})
    scope=context.get('scope',{})
    # Evidence for a different action on this chart may never promote the row.
    if not action or any(action.get(k)!=scope.get(k) for k in ('canonicalChartId','catalogRevision','scoreRevision')):
        return None
    intent=action.get('intent')
    chart=context.get('chartIdentity',{})
    if any(not chart.get(k) or chart[k]!=action.get(k) for k in ('canonicalChartId','sourceHash','chartRevision')):
        return None
    expected={'full_combo':'full_combo','fc':'full_combo','dondaful':'dondaful_combo','df':'dondaful_combo'}.get(row.get('target_key'))
    if expected and (intent!='crown_completion' or action.get('subtype')!=expected):
        return None
    if row.get('target_score') is not None and (intent!='score_improvement' or action.get('target_score')!=row['target_score']):
        return None
    if context.get('trainingDimension') and (intent!='dimension_training' or action.get('target',{}).get('dimension')!=context['trainingDimension']):
        return None
    expected_intent=('crown_completion' if expected else 'dimension_training' if context.get('trainingDimension')
                     else 'score_improvement' if row.get('target_score') is not None else row.get('intent'))
    if not expected_intent or intent!=expected_intent:
        return None
    if intent=='score_improvement' and evidence.get('estimate',{}).get('currentBestScore')!=row.get('score'):
        return None
    return evaluate(action,evidence,as_of=as_of)


def assess_row(row, *, context=None, as_of, model='R1.2-C', original_rank=1):
    """All diagnostics retained for audit even when run_refinement omits the action."""
    context=bound_context(row,context,as_of)
    training=evaluate_training(context)
    feedback=context.get('feedback',{})
    refs=[feedback['evidenceRef']] if feedback.get('evidenceRef') else []
    reach=_signal(reason='PERSONAL_REACHABILITY_UNKNOWN')
    interest=_signal(reason='INTEREST_UNKNOWN')
    assessment=feedback.get('target_assessment',{}).get('value')
    if assessment in ('too_high','slightly_high'):
        reach=_signal('blocked' if assessment=='too_high' else 'limited','OWNER_ACTION_TOO_HIGH',refs,
                      assessmentKind=feedback.get('assessmentKind'),value=assessment)
    elif assessment in ('too_low','slightly_low'):
        # Too easy is a progress/training issue, not evidence of poor capability.
        reach=_signal('limited','OWNER_ACTION_TOO_LOW',refs,value=assessment)
    elif assessment=='appropriate':
        reach=_signal('supported','OWNER_ACTION_PLAUSIBLE_NOT_PREDICTED',refs,value=assessment)
    preference=feedback.get('interest',{}).get('value')
    if preference in ('defer','not_interested','mixed'):
        interest=_signal('limited','OWNER_INTEREST_LOW',refs,value=preference)
    elif preference in ('willing','conditional'):
        interest=_signal('supported','OWNER_INTEREST_EXPRESSED',refs,value=preference)
    repeated=feedback.get('recent_repetition',{}).get('value') is True
    if repeated and preference in ('defer','not_interested','mixed'):
        interest=_signal('limited','RECENT_REPETITION_AND_LOW_INTEREST',refs,value=preference)
    cohort_args=context.get('cohortArguments',{})
    identity_fields={k:v for k,v in context.get('chartIdentity',{}).items()
                     if k in ('canonicalChartId','chartRevision','sourceHash')}
    cohort=evaluate_cohort(dict(row,**identity_fields),as_of=as_of,**cohort_args)
    signals=dict(reachability=reach,trainingValue=training['trainingValue'],technicalFit=training['technicalFit'],
                 interest=interest,progressPotential=training['progressPotential'],cohort=cohort)
    base=_base_evaluation(row,context,as_of) if context else None
    readiness=base['readiness'] if base else 'not_actionable'
    priority='normal'; reasons=[]
    if _completed(row,context):
        priority='excluded';readiness='not_actionable';reasons.append('TARGET_ALREADY_ACHIEVED')
    if model in ('R1.2-B','R1.2-C'):
        technical,stimulus=signals['technicalFit'],signals['trainingValue']
        if technical['status']=='blocked' or (context.get('trainingDimension') and stimulus['status']=='blocked'):
            priority='excluded';readiness='not_actionable'
            reasons+=technical['reasonCodes'] if technical['status']=='blocked' else stimulus['reasonCodes']
        elif technical['status']=='limited' or (context.get('trainingDimension') and stimulus['status']=='limited'):
            if priority!='excluded': priority='deprioritized'
            readiness='not_actionable';reasons.append('TRAINING_OR_TECHNICAL_LIMITATION')
        if context.get('trainingDimension') and (technical['status']!='supported' or stimulus['status']!='supported'):
            readiness='not_actionable';reasons.append('TRAINING_READY_EVIDENCE_INCOMPLETE')
    if model=='R1.2-C':
        if reach['status']=='blocked':
            priority='excluded';readiness='not_actionable';reasons+=reach['reasonCodes']
        elif reach['status']=='limited':
            if priority!='excluded': priority='deprioritized'
            readiness='not_actionable';reasons+=reach['reasonCodes']
        if interest['status']=='limited':
            if priority!='excluded': priority='deprioritized'
            reasons+=interest['reasonCodes']
    if model in ('R1.2-A','R1.2-C') and cohort['status']=='available':
        # A high conditional PB reference is caution only. No inverse probability
        # or quantile replaces the personal target; independent score gate applies.
        target_position=cohort.get('targetPosition') or {}
        if target_position.get('band')=='above_q75':
            if priority!='excluded': priority='deprioritized'
            reasons.append('TARGET_ABOVE_COHORT_IQR_NOT_PERSONAL_FAILURE')
    result=deepcopy(row)
    if base:
        base=deepcopy(base);base['readiness']=readiness
        if readiness=='not_actionable': base['eligiblePriority']=False
        result.update(action=deepcopy(context['action']),actionability=base,
                      familyId=context.get('familyId'))
    result['refinement']=dict(version='bot-r1.2',effectiveModel=model,signals=signals,
        decision=dict(readiness=readiness,priority=priority,reasonCodes=list(dict.fromkeys(reasons))),
        evidenceRefs=refs,originalRank=original_rank,structureObservations=training.get('structureObservations'))
    return result


def run_refinement(rows, *, contexts=None, as_of=None):
    if not isinstance(as_of,datetime) or not as_of.tzinfo:
        raise ValueError('Timezone-aware decision time required')
    baseline=deepcopy(list(rows));contexts=contexts or {}
    out={m:deepcopy(baseline) for m in MODELS}
    for model in MODELS[1:]:
        candidates=[]
        for rank,row in enumerate(baseline,1):
            ctx=bound_context(row,contexts.get(digest(row)),as_of)
            if not ctx and not _completed(row,{}):
                candidates.append(deepcopy(row));continue
            item=assess_row(row,context=ctx,as_of=as_of,model=model,original_rank=rank)
            if model=='R1.2-A' and item['refinement']['signals']['cohort']['status']!='available':
                candidates.append(deepcopy(row));continue
            if item['refinement']['decision']['priority']!='excluded':
                candidates.append(item)
        # Ordered constraints, never a weighted sum. Only explicit low-priority
        # actions move after normal candidates. Stable original order breaks ties.
        candidates.sort(key=lambda r: r.get('refinement',{}).get('decision',{}).get('priority')=='deprioritized')
        out[model]=candidates
    return out
