"""Nine owner-facing columns; private technical evidence stays in reports/JSON."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT));sys.dont_write_bytecode=True
from openpyxl import Workbook,load_workbook
from openpyxl.styles import Alignment,Font,PatternFill
from openpyxl.utils import get_column_letter
from scripts.recommendation_pilot.render_r19 import label,fmt,reason

HEADERS=['PB推荐（歌曲 / 当前PB）','稳定目标','PB挑战','V1 / V2对照','Cohort位置','节奏型匹配','可信等级','推荐理由','Owner评价']


def export(report_path,output):
    os.umask(0o077);report=json.loads(report_path.read_text());wb=Workbook();wb.remove(wb.active)
    by_chart={r['canonicalChartId']:r for r in report['rows']}
    def sheet(name):
        ws=wb.create_sheet(name);ws.append(HEADERS);return ws
    def append(ws,values,url=None):
        ws.append(values)
        for cell in ws[ws.max_row]:
            if isinstance(cell.value,str):cell.data_type='s'
        if url:ws.cell(ws.max_row,1).hyperlink=url
    def entry(ws,chart,variant='Full Model',prefix=''):
        row=by_chart[chart];p=report['predictions'][chart];d=report['decisions'][chart][variant]
        cohort=row['cohort'];rhythm=report['rhythm'][chart];structure=rhythm.get('summary',{})
        v1,v2=p['V1'],p['V2']
        compare=f"V1 稳定 {fmt(v1.get('stableScoreEstimate'))} / PB {fmt(v1.get('predictedPB'))}\nV2 稳定不支持 / PB代理 {fmt(v2.get('stablePBProxy'))} / PB {fmt(v2.get('predictedPB'))}\n校准区间：{d['agreement']['state']}"
        cohort_text='Q25 / Q50 / Q75：'+' / '.join(fmt(cohort.get(k)) for k in ('q25','q50','q75'))+'\nPB / 稳定 / 挑战：'+' / '.join(d['cohort']['positions'][k] for k in ('PB','stable','challenge'))
        fit=f"{d['personalRhythm']['status']}；{rhythm['extractionStatus']}\n12→24 {structure.get('transitions12To24','—')}，24→12 {structure.get('transitions24To12','—')}"
        append(ws,[prefix+label(row)+f"\n当前PB {row['currentPB']:,}",d['targets']['stable']['executableTarget'],
            d['targets']['pb_challenge']['executableTarget'],compare,cohort_text,fit,d['confidence'],reason(d),None],row['viewerUrl'])
    ws=sheet('最终PB推荐')
    seen=set()
    for kind,rows in report['models']['Full Model'].items():
        for row in rows:
            c=row['canonicalChartId']
            if c in seen:continue
            seen.add(c);entry(ws,c,prefix=f"{'稳定' if kind=='stable' else '挑战'} #{row['rank']} · ")
    if not seen:append(ws,['目前没有证据充分的执行建议',None,None,None,None,None,'Insufficient','不为凑数量降低门槛',None])
    ws=sheet('重点回归')
    for c in report['ownerReview']:entry(ws,c)
    ws=sheet('模型Top20对照')
    for variant,kinds in report['models'].items():
        seen=set()
        for kind,rows in kinds.items():
            for row in rows:
                if row['canonicalChartId'] in seen:continue
                seen.add(row['canonicalChartId']);entry(ws,row['canonicalChartId'],variant,prefix=variant+' · ')
        if not seen:append(ws,[variant,None,None,'V2稳定估计不支持，PB代理不能替代稳定证据',None,None,'待审阅','没有通过原B4的可执行目标',None])
    for variant,rows in report['historicalModels'].items():
        for row in rows:
            action=row['selectedAction']
            append(ws,[f"{variant} 历史35IPS · {label(row)}\nPB {row['currentPB']:,}",
                action['targetScore'] if action['kind']=='stable' else None,
                action['targetScore'] if action['kind']!='stable' else None,
                '历史冻结结果；不能当作同参数泛化对照',None,None,'历史基线','原排名和目标保留',None],row.get('viewerUrl'))
    for kind,rows in report['historicalFull'].items():
        for row in rows:
            target=row['selectedAction']['targetScore']
            append(ws,[f"R1.8 Full 20IPS · {kind} #{row['rank']} · {label(row)}\nPB {row['currentPB']:,}",
                target if kind=='stable' else None,target if kind=='pb_challenge' else None,
                '历史Full冻结结果；含旧V2 PB代理语义',None,None,row.get('confidence','历史基线'),
                '用于与R1.9实际推荐对照，不能把排名变化等同质量改善',None],row.get('viewerUrl'))
    ws=sheet('阅读说明')
    for text in ('证据等级不是成功概率；Code Validation Passed不代表Owner接受。',
        'V2稳定估计不支持；跨谱面PB代理仅供对照，不用于冒充稳定目标。',
        '20秒速Core计分上限是模型参考，不是物理极限或个人能力上限。',
        '需求ID954里鬼为Central Dogma Pt.1；彁里鬼为993。重点回归保留两者。',
        'Owner评价请填写：接受 / 过高 / 过低 / 不想打，并可附试打观察。',
        'Prediction Validation Pending；Real Recommendation Review Pending；Owner尚未验收。'):
        append(ws,[None,None,None,None,None,None,None,text,None])
    for ws in wb:
        ws.freeze_panes='B2';ws.auto_filter.ref=ws.dimensions;ws.sheet_view.showGridLines=False
        for c in ws[1]:c.font=Font(bold=True,color='FFFFFF');c.fill=PatternFill('solid',fgColor='245848')
        for i,width in enumerate((46,16,16,60,60,50,18,95,35),1):ws.column_dimensions[get_column_letter(i)].width=width
        for row in ws:
            for cell in row:cell.alignment=Alignment(vertical='top',wrap_text=True)
        for i in range(2,ws.max_row+1):ws.row_dimensions[i].height=85
    with output.open('xb') as handle:wb.save(handle)
    output.chmod(0o600);check=load_workbook(output)
    assert all(ws.max_column==9 and [c.value for c in ws[1]]==HEADERS for ws in check)
    assert all(c.data_type!='f' for ws in check for row in ws for c in row)
    assert all(ws.cell(i,9).value is None for ws in check for i in range(2,ws.max_row+1))
    assert all(not isinstance(c.value,str) or not c.value.startswith(('{','[')) for ws in check for row in ws for c in row)
    result=dict(sheets={ws.title:ws.max_row-1 for ws in check},columns=HEADERS,
        sha256=sha256(output.read_bytes()).hexdigest(),ownerEvaluationBlank=True,noFormulas=True)
    (output.parent/'excel-validation.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    return result


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    for key in ('report','output'):parser.add_argument('--'+key,type=Path,required=True)
    args=parser.parse_args()
    print(json.dumps(export(args.report,args.output),ensure_ascii=False))
