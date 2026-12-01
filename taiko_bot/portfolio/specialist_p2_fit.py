"""Per-axis admissibility and progression; all ratios use the same Rating version."""
from statistics import median

TIMED = ('stamina','speed','rhythm','complex')


def _judgements(chart, notes):
    try:
        g, ok, ng = (int(chart.record[k]) for k in ('good_cnt','ok_cnt','ng_cnt'))
    except (ValueError,TypeError,KeyError):
        return None
    if not notes or min(g,ok,ng)<0 or g+ok+ng != notes:
        return None
    return g,ok,ng


def evaluate(chart, dim, v1, v2, stimulus, source_names, historical, *, use_structure):
    """Assess one training intent. Ratings measure load; timed evidence measures its specificity."""
    out=dict(eligible=False, reasons=[], demand={}, bottlenecks={}, progression=None,
             stimulus={}, evidenceStatus='有限', fit='未准入', sources=sorted(source_names))
    failures=out['reasons']
    row1, row2 = v1 or {}, v2 or {}
    loads={name: row['ratios'] for name,row in (('v1',row1),('v2',row2)) if row.get('ratios')}
    ratios=[v[dim] for v in loads.values() if dim in v]
    if not ratios:
        failures.append('缺少该维度的个人能力参照')
        return out
    out['demand']={name:dict(ratio=ratios_by_dim[dim], required=row['demand'][dim],
                            actual=row['actual'].get(dim))
                   for name,row in (('v1',row1),('v2',row2))
                   if (ratios_by_dim:=loads.get(name,{})) and dim in ratios_by_dim}
    advancing=[x for x in out['demand'].values() if (x['actual'] is None and not chart.record)
               or (x['actual'] is not None and x['required']>x['actual'])]
    if not advancing:
        failures.append('当前单谱表现已达到两版参照练习水平')
    focus=median(ratios)
    out['loadRatio']=focus
    out['progression']='巩固' if focus<.93 else '进阶' if focus<=1.015 else '挑战'
    if not .80 <= focus <= 1.085:
        failures.append('专项负荷偏离可练习范围')
    bottlenecks={name:{d:round(val,4) for d,val in v.items() if d!=dim and val>1.075}
                 for name,v in loads.items()}
    out['bottlenecks']=bottlenecks
    if any(max(other.values(),default=0)>1.16 or len(other)>=3 for other in bottlenecks.values()):
        failures.append('多维负荷过高或另一维超出当前能力')
    out['maxOtherRatio']=max((val for v in loads.values() for d,val in v.items() if d!=dim),default=None)
    previous = next((h for h in historical if h.module=='specialist' and h.kind=='train_'+dim),None)
    out['previousStatus']=previous.status if previous else None
    if previous and previous.status=='REJECT':
        failures.append('Owner 已拒绝相同谱面与练习方向')
    if not source_names:
        failures.append('此谱缺少对应方向的候选来源')

    # An unplayed chart may be supported by normalized demand and verified note
    # structure. No absent PB/judgement is used as a personal score or deficit.
    current_accuracy=row2.get('accuracy') if row2.get('accuracy') is not None else row1.get('accuracy')
    if current_accuracy==1:
        failures.append('已有全精度表现，缺少继续练习证据')
    struct = stimulus if stimulus and stimulus.status=='available' and stimulus.chart_id==chart.chart_id else None
    bound_hash=(chart.evidence.get('rhythm') or {}).get('sourceHash')
    if struct and (not bound_hash or struct.source_hash!=bound_hash):
        struct=None
    timed = struct.dimensions.get(dim) if struct else None
    out['stimulusSourceHash']=struct.source_hash if struct else None
    competing = {d:s.coverage for d,s in struct.dimensions.items() if d!=dim and s.supported} if struct else {}
    out['otherStructuralCoverage']=competing
    if use_structure and timed and timed.supported and sum(
            c>=max(.40,timed.coverage*1.6,timed.coverage+.15) for c in competing.values())>=2:
        failures.append('两项其他专项均持续覆盖较大区段，目标刺激不集中')
    if dim in TIMED:
        if use_structure:
            if not timed or not timed.supported:
                failures.append('缺少足够集中的已绑定连续专项区段')
            out['stimulus']=dict(description=timed.description if timed else '缺少已核验区段',
                                 duration=timed.duration if timed else None,
                                 coverage=timed.coverage if timed else None, supported=bool(timed and timed.supported))
        else:
            out['stimulus']=dict(description='仅六维候选对照，尚未验证区段',duration=None,coverage=None)
    elif dim=='accuracy_power':
        notes=row2.get('totalNotes') or (chart.evidence.get('feature') or {}).get('combo')
        judgements=_judgements(chart,notes)
        if not judgements or not row1.get('actual') or not row2.get('actual'):
            failures.append('缺少完整判定或双版本精度贡献')
        if judgements:
            g,ok,ng=judgements
            if ok<2 or ok<4*ng or ng/notes>.015:
                failures.append('实绩误差未集中在可改善的可判定上')
            out['stimulus']=dict(description=f'该谱记录有 {ok} 个可、{ng} 个不可；以减少可为练习目标',
                                 duration=None,coverage=None,judgementNotes=notes,ok=ok,ng=ng)
        # Multiple physical demands near the ceiling make precision practice
        # unsuitable even where timing errors dominate the recorded judgements.
        if use_structure and sum(c>=.40 for c in competing.values())>=2:
            failures.append('多个高负荷技术区段贯穿谱面，精度难以独立练习')
        if any(sum(r>=1.0 for k,r in v.items() if k in TIMED or k=='burst')>=3 for v in loads.values()):
            failures.append('至少三项技术负荷同时抵近上限，精度刺激不够集中')
    elif dim=='big_song':
        ceiling=(chart.evidence.get('row') or {}).get('scoreCeiling')
        score=chart.current_pb
        if not row1.get('actual') or type(ceiling) is not int or type(score) is not int or not 0<score<ceiling:
            failures.append('缺少大歌力实绩或可核验的计分空间')
        else:
            out['stimulus']=dict(description=f'按现有计分参照仍有 {ceiling-score:,} 分空间，核验 V1 大歌力负荷',
                                 duration=None,coverage=None,scoreRoom=ceiling-score,
                                 observedContribution=row1['actual'][dim],referenceContribution=row1['demand'][dim],
                                 overallRatingV2=row2.get('overallDemand'))
    if not failures:
        out.update(eligible=True,fit=out['progression']+'练习',evidenceStatus='有实际成绩' if chart.record else '未玩谱面与个人能力匹配')
    return out


def choice_key(item):
    cid, dim, row = item
    # Confidence in fit, existing approvals and progression remain separate
    # criteria. A recommendation's difficulty does not increase its priority.
    reviewed={'ACCEPT':0,'ADJUST':2}.get(row['previousStatus'],1)
    return (reviewed, row['progression']=='挑战', sum(len(v) for v in row['bottlenecks'].values()),
            -len(row['sources']),abs(row['loadRatio']-.96), cid,dim)


def select(evaluations, diagnosis, families):
    options=sorted(((cid,d,row) for cid,axes in evaluations.items() for d,row in axes.items()
                    if row['eligible']),key=choice_key)
    selected,used=[],set()
    weak={d for d,v in diagnosis.items() if v['confirmed']}
    def take(match):
        item=next((x for x in options if families[x[0]] not in used and match(x)),None)
        if item:
            selected.append(item)
            used.add(families[item[0]])
        return item
    # First cover confirmed axes with a supported option, then distinct weak
    # charts. Finally offer different bounded progression levels if supported.
    for dim in sorted(weak,key=lambda d:-(diagnosis[d]['relativeDeficit'] or 0)):
        if len(selected)<3:
            take(lambda x: x[1]==dim)
    while len(selected)<3 and take(lambda x:x[1] in weak):
        pass
    while len(selected)<6 and take(lambda x:x[2]['previousStatus']=='ACCEPT'):
        pass
    for stage in ('巩固','进阶'):
        if len(selected)<6 and all(x[2]['progression']!=stage for x in selected):
            take(lambda x:x[2]['progression']==stage)
    while len(selected)<6 and take(lambda x:True):
        pass
    return selected
