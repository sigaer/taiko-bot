"""Small owner-facing workbook; complete machine evidence stays in JSON."""
import argparse
from hashlib import sha256
from itertools import groupby
import json
import os
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[2]));sys.dont_write_bytecode=True
from openpyxl import Workbook,load_workbook
from openpyxl.styles import Font,PatternFill,Alignment
from openpyxl.utils import get_column_letter

def append(ws, values):
    ws.append(values)
    for c in ws[ws.max_row]:
        if isinstance(c.value,str):c.data_type='s'


COURSES={1:'简单',2:'普通',3:'困难',4:'鬼',5:'里鬼'}
CONFIDENCE={'High':'高','Medium':'中','Low':'低','unknown':'未知'}
STATES={'both_agree':'一致','both_disagree':'分歧','v1_only':'仅V1有效','v2_only':'仅V2有效',
        'neither_valid':'均无有效预测','both_valid_incomparable':'不可直接比较'}
POSITIONS={'below_q25':'低于Q25','q25_to_q50':'Q25–Q50','at_q50':'Q50','q50_to_q75':'Q50–Q75','above_q75':'高于Q75','unknown':'未知'}
GROUPS={'ordinary_16':'普通16分','continuous_12':'连续12分','continuous_24':'连续24分','mixed_12_24':'12+24混合'}


def export(original,report_path,output):
    os.umask(0o077)
    report=json.loads(report_path.read_text());old_hash=sha256(original.read_bytes()).hexdigest()
    assert report['scoringReference']['rollSpeedIPS']==20
    wb=Workbook();wb.remove(wb.active)
    def sheet(name,headers):
        ws=wb.create_sheet(name);append(ws,headers);return ws
    def song(ws,row):
        # Keep chart identity through the human course label and a clickable song.
        if row.get('viewerUrl'):
            for c in ws[ws.max_row]:
                if c.value==row.get('title'):c.hyperlink=row['viewerUrl'];c.style='Hyperlink';break
    def add_action(ws,row,prefix=()):
        a=row['selectedAction'];target=a['targetScore']
        append(ws,[*prefix,row['title'],COURSES.get(row['level'],str(row['level'])),row['currentPB'],target,
            target-row['currentPB'],CONFIDENCE.get(row.get('confidence'),'历史基线'),
            POSITIONS.get(row.get('targetPosition'),'历史基线')]);song(ws,row)
    ws=sheet('推荐Top20',['目标类型','排名','歌曲（点击看谱）','难度','当前PB','建议目标','提升分数','证据等级','目标群体位置'])
    full=report['fusion']['models']['Full Model']
    for kind,label in (('stable','稳健目标'),('pb_challenge','PB挑战')):
        for r in full[kind]:add_action(ws,r,(label,r['rank']))
    if not full['pb_challenge']:append(ws,['PB挑战',None,'目前证据不足，暂不生成激进目标'])
    append(ws,['说明',None,'本次V1/V2预测统一20次/秒；证据等级不是成功率。V2稳健值是跨谱面PB代理。'])
    append(ws,['计分上限',None,'单音满分×音符数 + 按20次/秒计算的有效连打数×100（气球沿用Core规则）；不是个人能力上限。'])
    cross={r['canonicalChartId']:r for r in report['crossValidation']['rows']}
    ws=sheet('重点歌曲对照',['歌曲（点击看谱）','难度','实际PB','V1 稳健 / PB','V2 稳健代理 / PB','20秒速计分上限',
        '模型关系','群体 Q25 / Q50 / Q75','Full 稳健 / 挑战目标','证据等级','个人节奏匹配','真实节奏结构','Owner判断（待填）','观察或试打结果（待填）'])
    def pair(a,b):return ' / '.join(format(v,',') if type(v) is int else '—' for v in (a,b))
    for chart,case in report['ownerReview'].items():
        r=case.get('row') or {};c=cross[chart];models=c['models'];d=case['decisions']['Full Model'];targets=d['targets']
        q=r.get('cohort',{});summary=case.get('rhythm',{}).get('summary',{});long=summary.get('longestContinuousNotes',{})
        structure=(f"最长12分 {long.get('12',0)}音；24分 {long.get('24',0)}音；混合 {summary.get('longestMixedNotes',0)}音" if summary else '未知')
        append(ws,[r.get('title'),COURSES.get(r.get('level')),r.get('currentPB'),
            *[pair(models[m]['stableScoreEstimate'],models[m]['predictedPB']) for m in ('V1','V2')],
            models['V1']['referenceScoreCeiling'],STATES[c['state']],
            ' / '.join(format(q[k],',') if type(q.get(k)) in (int,float) else '—' for k in ('q25','q50','q75')),
            pair(targets['stable']['executableTarget'],targets['pb_challenge']['executableTarget']),CONFIDENCE[d['confidence']],
            {'unknown':'样本不足 / 未知','compatible':'有相容证据','mismatch':'存在负残差证据'}.get(d.get('personalFit',{}).get('status'),'未知'),
            structure,None,None]);song(ws,r)
    ws=sheet('模型Top20比较',['模型','目标类型','排名','歌曲（点击看谱）','难度','当前PB','目标','提升分数','证据等级','目标群体位置'])
    for name,kinds in report['fusion']['models'].items():
        for kind,rows in kinds.items():
            label='稳健' if kind=='stable' else 'PB挑战'
            if not rows:append(ws,[name,label,None,'无可执行目标'])
            for r in rows:add_action(ws,r,(name,label,r['rank']))
    for name,rows in report['baselineModels'].items():
        for r in rows:add_action(ws,r,(name+' 历史冻结35IPS','历史目标',r['rank']))
    ws=sheet('个人节奏画像',['模型','节奏型','可用训练谱面','可用留出谱面','匹配训练歌曲族','匹配留出歌曲族',
        '训练原始残差中位数','留出原始残差中位数','训练调整残差','留出调整残差','结论'])
    for model,key in (('V1','personalRhythmProfile'),('V2','v2PersonalRhythmProfile')):
        for group,g in report[key]['groups'].items():
            append(ws,[model,GROUPS.get(group,group),g['rawTrain']['chartCount'],g['rawHoldout']['chartCount'],
                g['train']['familyCount'],g['holdout']['familyCount'],g['rawTrain']['medianResidual'],g['rawHoldout']['medianResidual'],
                g['train']['medianAdjustedResidual'],g['holdout']['medianAdjustedResidual'],
                {'unknown':'未知：匹配样本不足或结果不一致','compatible':'相容','systematic_negative_residual':'负残差在留出复现'}[g['status']]])
            for col in (9,10):ws.cell(ws.max_row,col).number_format='0.00%'
    append(ws,['说明','残差=实际PB−预测PB；负值表示模型高估。调整残差以计分上限归一化。'])
    append(ws,['匹配规则','不要求同难度或同星级；控制计分空间、主要特征、邻居样本量，并排除同歌曲族。'])
    append(ws,['留出限制','V2按歌曲族严格隔离训练与留出；V1仅排除目标，不能据此声称泛化改善。'])
    ws=sheet('NEKO局部结构',['类型','小节','开始秒','结束秒','音符数','节奏序列（分音符×间隔数）','转换数','起始BPM','结束BPM'])
    neko=report['rhythm']['song:1096:course:5']
    # Complete mixed runs plus substantial continuous runs, not raw events/JSON.
    for m in neko.get('mixedPatterns',[]):
        pattern=' → '.join(f'{value}×{len(list(items))}' for value,items in groupby(m['pattern']))
        append(ws,['12+24混合',','.join(map(str,m['measures'])),round(m['start']['seconds'],3),round(m['end']['seconds'],3),
            m['noteCount'],pattern,m['localComplexity']['transitionCount'],m['start']['bpm'],m['end']['bpm']])
    for s in neko.get('segments',[]):
        if s['subdivision'] not in (12,24) or s['noteCount']<6:continue
        append(ws,[str(s['subdivision'])+'分连续',','.join(map(str,s['measures'])),round(s['start']['seconds'],3),
            round(s['end']['seconds'],3),s['noteCount'],f"{s['subdivision']}×{s['noteCount']-1}",0,s['start']['bpm'],s['end']['bpm']])
    append(ws,['说明','时间从#START开始；相邻段可能共用端点，音符数不能直接相加。完整事件与全部转换见详细分析。'])
    for ws in wb:
        ws.freeze_panes='C2';ws.auto_filter.ref=ws.dimensions;ws.sheet_view.showGridLines=False
        for c in ws[1]:c.font=Font(bold=True,color='FFFFFF');c.fill=PatternFill('solid',fgColor='185747')
        for i in range(1,ws.max_column+1):
            title=str(ws.cell(1,i).value)
            ws.column_dimensions[get_column_letter(i)].width=36 if any(v in title for v in ('歌曲（','序列','结构','结论','观察')) else 23
        for cells in ws:
            for c in cells:c.alignment=Alignment(wrap_text=True,vertical='top')
        for i in range(2,ws.max_row+1):ws.row_dimensions[i].height=42
    with output.open('xb') as stream:wb.save(stream)
    output.chmod(0o600);checked=load_workbook(output)
    assert len(checked.sheetnames)==5 and max(ws.max_column for ws in checked)==14
    assert all(c.data_type!='f' for ws in checked for row in ws for c in row)
    assert all(not isinstance(c.value,str) or not c.value.startswith(('{','[')) for ws in checked for row in ws for c in row)
    assert sha256(original.read_bytes()).hexdigest()==old_hash
    assert checked['重点歌曲对照'].max_row==len(report['ownerReview'])+1
    assert checked['重点歌曲对照']['A1'].value=='歌曲（点击看谱）'
    assert all(checked['重点歌曲对照'].cell(i,col).value is None
               for i in range(2,checked['重点歌曲对照'].max_row+1) for col in (13,14))
    result=dict(originalFileUnchanged=True,sheets={ws.title:dict(rows=ws.max_row,columns=ws.max_column) for ws in checked},
        sha256=sha256(output.read_bytes()).hexdigest(),output=str(output))
    (output.parent/'excel-validation.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    return result


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    for key in ('original','report','output'):parser.add_argument('--'+key,type=Path,required=True)
    args=parser.parse_args();print(json.dumps(export(args.original,args.report,args.output),ensure_ascii=False))
