"""Private Owner-readable candidate comparisons, structure and individual goals."""
from .portfolio_owner import DIMS, LABELS, difficulty, ranked
from taiko_bot.portfolio.review_versions import actions_by_key

AXES={**DIMS,'burst':'爆发'}
KINDS={'clear':'Clear','full_combo':'FC','dondaful_combo':'DF'}


def fmt(value, percent=False):
    if value is None:
        return '—'
    return f'{value:+.1%}' if percent else f'{value:.2f}'


def source_ids(source):
    return {cid for ids in source.values() for cid in ids}


def goal_lines(bundle):
    lines=['# 第二轮推荐清单','']
    for module in LABELS:
        lines.extend([f'## {LABELS[module]}',''])
        entries=ranked(bundle,module)
        for card,g in entries:
            score=f" · 正式分数线 {g['target']:,}" if module=='flag' else ''
            challenge=f" · 可选挑战 {g['challenge']:,}" if g['challenge'] else ''
            lines.extend([f"{g['rank']}. **{card['title']}** · {difficulty(card)} · {g['status']} → "
                          f"{g['goal']}{score}{challenge}。{g['reason']} {g['evidence']['summary']}。"])
        lines.append('')
    lines.extend(['## 同谱多目标',''])
    for c in bundle['cards']:
        if len(c['goals'])>1:
            lines.append('- '+c['title']+' · '+difficulty(c)+' · '+' / '.join(g['goal'] for g in c['goals']))
    return lines


def specialist_report(tech, archive, review):
    details=tech['diagnostics']['modules']['specialist']['module_details']
    diagnosis=details['diagnosis']
    retrieval=details['retrieval']
    charts=tech['charts']
    def name(cid):
        c=charts.get(cid,{})
        return f"{c.get('title',cid)} · {difficulty(c)}" if c else cid
    lines=['# Rating 专项对照与弱项诊断','',
           '相对缺口是本轴已玩谱面的 Top20 成绩与同轴满成绩之间的相对空间，减去同版本各轴空间的中位数。下表的原始画像仅供查阅。比较和准入使用同版本归一化结果。',
           '', '| 维度 | V1 画像 / 相对缺口 | V2 画像 / 相对缺口 | 综合缺口 | 结论及信心 |',
           '|---|---|---|---|---|']
    for dim,row in diagnosis.items():
        def cell(model):
            axis=row[model]
            if not axis:
                return '无同名轴'
            return fmt(axis.get('officialProfile'))+' / '+fmt(axis['relativeDeficit'],True)
        lines.append(f"| {row['label']} | {cell('v1')} | {cell('v2')} | {fmt(row['relativeDeficit'],True)} | "
                     f"{'确认弱项' if row['confirmed'] else '未确认为弱项'} · {row['confidence']} |")
    for dim,r in diagnosis.items():
        lines.append('')
        lines.append('**'+r['label']+'**　'+r['explanation'])
        for source,e in r['supportingPerformance'].items():
            lines.append(f"- {source.upper()} 有 {e['coverage']} 张有效观察；Top20 中近期进步 {e['recentImprovedTop20']} 张。"
                         +'贡献示例：'+'、'.join(name(cid) for cid in e['top20'][:3])+'。')
    lines+=['','## 三路候选','',
            '| 来源 | 独立谱面数 |','|---|---:|']
    for k,label in (('v1','Rating V1 Specialist 六个原榜'),('v2','Rating V2 Specialist'),('structure','国行已绑定时序结构检索')):
        lines.append(f"| {label} | {len(source_ids(retrieval[k]))} |")
    v1,v2=(source_ids(retrieval[k]) for k in ('v1','v2'))
    lines.extend([f"| 两版 Rating 共同检出 | {len(v1 & v2)} |",
                  f"| 仅 V1 检出（与 V2 对照） | {len(v1-v2)} |",
                  f"| 仅 V2 检出（与 V1 对照） | {len(v2-v1)} |"])
    lines+=[f"| 合并去重 | {len(retrieval['combined'])} |",
            f"| 准入 | {len(retrieval['eligible'])} |",f"| 原 V1 候选中仍合格 | {len(retrieval['retained'])} |",
            f"| 新发现且合格 | {len(retrieval['newlyDiscovered'])} |",
            f"| 未通过专项准入 | {len(retrieval['excluded'])} |",'',
            '全部来源名单、合并名单、入选/候补及逐谱排除原因见同目录 specialist-candidates.json。']
    comparison=details['rhythm_comparison']
    lines+=['','## 节奏结构的影响','',comparison['notes'],
            '', '仅双版本 Rating 的六席：'+'、'.join(name(c) for c in comparison['without']),
            '', '加入实际结构后的六席：'+'、'.join(name(c) for c in comparison['with']),
            '', '新增：'+('、'.join(name(c) for c in comparison['introduced']) or '无')+
            '。移出：'+('、'.join(name(c) for c in comparison['removed']) or '无')+'。']
    selected=dict(details['selected'])
    lines+=['','## 第一轮六张专项谱面的复核','']
    for key,(c,g) in actions_by_key(archive).items():
        if g['module']!='specialist':
            continue
        cid=c['chart_id']
        old=review['history']['records'][key]
        lines.extend(['',f"### {c['title']} · {difficulty(c)}",'',
                      f"原目标为{g['goal']}，原审核为 {old['status']}。{old['note']}"])
        for model in ('v1','v2'):
            positions=[f"{AXES[dim]}第 {ids.index(cid)+1} 名" for dim,ids in retrieval[model].items() if cid in ids]
            lines.append(f"- Rating {model.upper()} 专项来源 · "+('、'.join(positions) or '该版本的专项榜未检出')+'。')
        axis=g['kind'].removeprefix('train_')
        for d,e in details['evaluations'].get(cid,{}).items():
            if d!=axis and not e['eligible'] and d not in ('stamina','complex'):
                continue
            support=e['stimulus'].get('description','')
            ratio=', '.join(m.upper()+' '+fmt(q['ratio']) for m,q in e['demand'].items())
            lines.append(f"- {AXES[d]} · {'可练习' if e['eligible'] else '未准入'}。{support} "
                         f"需求/能力 {ratio or '—'}。"+'；'.join(e['reasons']))
        lines.append('本轮：'+('入选'+AXES[selected[cid]] if cid in selected else
                              '仍为合格候补' if cid in retrieval['eligible'] else '保留历史审核，当前证据未达准入条件')+'。')
    return lines


def stimulus_report(tech,stimuli,archive,bundle):
    lines=['# 训练刺激报告','','使用既有谱面时间线，按国行谱面身份及原谱来源核对。'
           '有效时长剔除长停顿和跨长音、延迟边界的间隔。覆盖比例使用有效时长作为分母。','']
    available=[s for s in stimuli.values() if s['status']=='available']
    lines.append(f'国行候选上下文 {len(stimuli)} 张，成功绑定完整时间线 {len(available)} 张。')
    for axis in ['stamina','speed','rhythm','complex']:
        n=sum(s['dimensions'][axis]['supported'] for s in available)
        lines.append(f"- {AXES[axis]}有 {n} 张达到本轮结构检索条件。")
    ids=dict.fromkeys(c['chart_id'] for b in (archive,bundle) for c,_ in ranked(b,'specialist'))
    for cid in ids:
        c=tech['charts'].get(cid)
        if not c:
            continue
        s=stimuli.get(cid,{})
        lines.extend(['',f"## {c['title']} · {difficulty(c)}",''])
        if s.get('status')!='available':
            lines.append('缺少同源完整谱面时间线。')
            continue
        for axis,d in s['dimensions'].items():
            lines.append(f"- {AXES[axis]} · {d['duration']:.1f} 秒，占 {d['coverage']:.1%}。{d['description']}")
    return lines


def crown_report(tech):
    d=tech['diagnostics']['modules']['crown']['module_details']
    lines=['# 皇冠与通关候选对照','','| 下一目标 | 实际状态候选 | 专用评估准入 | 最终入选 |',
           '|---|---:|---:|---:|']
    for kind,row in d['pools'].items():
        lines.append(f"| {KINDS[kind]} | {row['candidate']} | {row['admitted']} | {row['selected']} |")
    missing=sum(e.get('next_action')=='clear' and e.get('exclusion')=='verified_gauge_and_requirement_needed'
                for e in d['evaluations'].values())
    lines+=['',f"本轮有 {missing} 张未通关谱缺少可核验的魂槽记录与通关条件。"
            "第一轮报告有 210 张 FC、283 张 DF 候选，本轮分别按专用评估器重新核资格。"]
    lines+=['',d['composition_reason'],'','## 第一轮已获接受的 DF','']
    for r in d['accepted_pool']:
        state='本轮入选' if r['selected'] else '合格候补' if r['eligible'] else str(r['exclusion'])
        lines.append(f"- {r['title']} · {state}。原 DF 动作保持 ACCEPT。")
    lines+=['','逐谱当前状态、实际下一动作、专用判定、剩余差距、能力与难度适配及排除原因见 achievement-candidates.json。']
    return lines
