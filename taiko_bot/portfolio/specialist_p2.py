"""Retrieve full per-source pools, evaluate each direction, and compose six training actions."""
from collections import defaultdict

from .contracts import EvidenceBundle, ModuleResult, RecommendationAction
from .specialist_p2_profile import profiles
from .specialist_profile import LABELS
from .specialist_p2_fit import TIMED, evaluate, select


def _index(ranked):
    return {(chart,dim) for dim,ids in ranked.items() for chart in ids}


def prepare(current, rating_path, v2_csv, charts, *, legacy_by_dimension, recent_changes, stimuli, feedback):
    base, v2_rows, v2_ranked, diagnosis, profile_meta=profiles(
        current,rating_path,v2_csv,charts,legacy_by_dimension,recent_changes)
    original=base['legacy']
    chart_map={c.chart_id:c for c in charts}
    structures=defaultdict(list)
    for cid,s in stimuli.items():
        chart=chart_map.get(cid)
        if (not chart or s.status!='available' or not s.source_hash or s.chart_id!=cid or
                s.source_hash!=(chart.evidence.get('rhythm') or {}).get('sourceHash')):
            continue
        for d,practice in s.dimensions.items():
            if d in TIMED and practice.supported:
                structures[d].append(cid)
    pools={'v1':_index(original),'v2':_index(v2_ranked),'structure':_index(structures)}
    combined={cid for pool in pools.values() for cid,_ in pool}
    historical={cid for cid,actions in feedback.items() if any(a.module=='specialist' for a in actions)}
    families={c.chart_id:c.family for c in charts}
    full, ablation, excluded = {},{},{}
    for cid in sorted(combined|historical):
        chart=chart_map.get(cid)
        if chart is None:
            excluded[cid]=['未绑定当前国行可用谱面']
            continue
        full[cid],ablation[cid]={},{}
        reasons=set()
        for d in LABELS:
            sources={name for name,ids in pools.items() if (cid,d) in ids}
            # Audit all six axes of previously reviewed songs even if no source
            # retrieves that chart in the particular direction.
            if not sources and cid not in historical:
                continue
            args=(chart,d,base['observations'].get(cid),v2_rows.get(cid),stimuli.get(cid))
            prior=feedback.get(cid,())
            scored=evaluate(*args,sources,prior,use_structure=True)
            full[cid][d]=scored
            reasons.update(scored['reasons'])
            if sources-{'structure'}:
                ablation[cid][d]=evaluate(*args,sources-{'structure'},prior,use_structure=False)
        if not any(row['eligible'] for row in full[cid].values()):
            excluded[cid]=sorted(reasons) or ['仅 V2 爆发轴入池，缺少独立的六维目标方向']
    selected=select(full,diagnosis,families)
    without=select(ablation,diagnosis,families)
    old={x[0]:x[1] for x in without}
    new={x[0]:x[1] for x in selected}
    eligible={c for c,r in full.items() if any(v['eligible'] for v in r.values())}
    legacy_ids={c for c,_ in pools['v1']}
    return dict(selected=list(new.items()),diagnosis=diagnosis,profiles=profile_meta,evaluations=full,
                weakDimensions=[d for d in LABELS if diagnosis[d]['confirmed']],
                retrieval=dict(v1=original,v2=v2_ranked,structure=dict(structures),combined=sorted(combined),
                               retained=sorted(eligible&legacy_ids),newlyDiscovered=sorted(eligible-legacy_ids),
                               excluded=excluded,eligible=sorted(eligible),backups=sorted(eligible-new.keys())),
                rhythm_comparison={'without':list(old),'with':list(new),'introduced':sorted(new.keys()-old.keys()),
                                   'removed':sorted(old.keys()-new.keys()),'changedAxis':[c for c in new if c in old and new[c]!=old[c]],
                                   'withoutAxes':old,'withAxes':new,
                                   'notes':'同一玩家、两版 Rating、原谱面与练习区间；对照组关闭结构召回及持续时间、覆盖与多负荷门控。'})


def generate(snapshot):
    prepared=snapshot.context['specialist_p2']
    charts={c.chart_id:c for c in snapshot.charts}
    actions=[]
    for cid,dim in prepared['selected']:
        c=charts[cid]
        row=prepared['evaluations'][cid][dim]
        diag=prepared['diagnosis'][dim]
        label=LABELS[dim]
        stim=row['stimulus']
        explanation=stim.get('description','')
        if dim in TIMED:
            explanation+=f"，合计 {stim['duration']:.1f} 秒，占有效时段 {stim['coverage']:.0%}"
        demand=row['demand']
        loads='、'.join(f"{n.upper()} {r['ratio']:.0%}" for n,r in demand.items())
        reason=f"{explanation}。对应个人能力的负荷为 {loads}。"
        summary=('当前相对弱项' if diag['confirmed'] else '独立训练机会')+'，'+row['evidenceStatus']
        goal='练习'+label+' · '+row['progression']
        actions.append(RecommendationAction('specialist',cid,'train_'+dim,
            f'当前 PB {c.current_pb:,}' if c.current_pb else '暂无该谱 PB',goal,reason,
            EvidenceBundle('中',summary,dict(dimension=dim,weak=diag['confirmed'],fit=row,
                           sources=row['sources'],relativeDeficit=diag['relativeDeficit'])),
            weak_dimensions=(dim,) if diag['confirmed'] else ()))
    count=sum(bool(a.weak_dimensions) for a in actions)
    return ModuleResult('specialist',tuple(actions),dict(prepared,weakCount=count,weakShortfall=max(0,3-count),
                                                        shortfall=6-len(actions)))
