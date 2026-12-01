"""Replace only the reviewed precision slot, keeping every accepted payload and version."""
from .contracts import EvidenceBundle,ModuleResult,RecommendationAction
from .phase2_composer import FrozenModule


def generate(snapshot):
    material=snapshot.context['precision_round4']
    archive=material['archive']
    # FrozenModule uses serialized JSON lists for evidence round-trip.
    from .contracts import plain
    archive=plain(archive)
    prior=FrozenModule('specialist',archive).generate(snapshot)
    selected=[]
    for action in prior.candidates:
        if action.kind!='train_accuracy_power':
            selected.append(action)
            continue
        winner=material['winner']
        if winner is None:
            continue
        cid,row=winner
        chart=next(c for c in snapshot.charts if c.chart_id==cid)
        m=row['timeline']
        reason=(f"整谱稳定练习覆盖 {m['whole']['stable']:.0%}，最后四分之一为 {m['lastQuarter']['stable']:.0%}，"
                f"末四小节为 {m['lastFourBars']['stable']:.0%}。整谱记录 {row['judgements']['good']} 良、"
                f"{row['judgements']['ok']} 可、{row['judgements']['ng']} 不可，适合练习把可打成良。")
        summary=f"精度是当前相对弱项，V2 需求为该维度个人能力的 {row['load']:.0%}"
        evidence=EvidenceBundle('中',summary,dict(dimension='accuracy_power',weak=True,model='native-rating-v2',
                    sourceHash=m['sourceHash'],fit=row))
        selected.append(RecommendationAction('specialist',cid,'train_accuracy_power',f'当前 PB {chart.current_pb:,}',
            '练习精度 · '+row['stage'],reason,evidence,weak_dimensions=('accuracy_power',)))
    return ModuleResult('specialist',tuple(selected),{'replacedPrecision':material['winner'] is not None})
