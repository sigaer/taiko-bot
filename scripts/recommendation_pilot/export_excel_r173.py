"""Append six PB sheets to a new private workbook, preserving all R1.7.2 cells.

Run with an existing openpyxl interpreter under the memory QA wrapper. This
offline dependency is not added to the production Bot environment.
"""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
from openpyxl import load_workbook
from openpyxl.styles import Alignment,Font,PatternFill
from openpyxl.utils import get_column_letter

DIFFICULTY={1:'简单',2:'普通',3:'困难',4:'魔王（表）',5:'里魔王'}
POSITIONS={'unknown':'未知','below_q25':'低于Q25','above_q75':'高于Q75','q25_to_q50':'Q25–Q50','q50_to_q75':'Q50–Q75','at_q50':'等于Q50'}


def signature(ws):
    data=dict(cells=[(c.coordinate,c.value,c.data_type,c.number_format,c.hyperlink.target if c.hyperlink else None,
                      str(c.font),str(c.fill),str(c.alignment)) for row in ws for c in row],
        freeze=ws.freeze_panes,filter=ws.auto_filter.ref,
        columns={k:(v.width,v.hidden) for k,v in ws.column_dimensions.items()},
        rows={k:(v.height,v.hidden) for k,v in ws.row_dimensions.items()})
    return sha256(json.dumps(data,ensure_ascii=False,sort_keys=True,default=str).encode()).hexdigest()


def append(ws,values):
    index=ws.max_row+1
    for col,value in enumerate(values,1):
        if value is None:value='未知／无建议'
        if isinstance(value,(dict,list)):value=json.dumps(value,ensure_ascii=False,separators=(',',':'))
        if isinstance(value,str) and len(value)>30000:value=value[:29900]+'……完整证据见 pb-comparison.json'
        cell=ws.cell(index,col,value)
        if isinstance(value,str):
            cell.data_type='s'
            if value.startswith('https://viewer.sakura-bot.cn/'):
                cell.hyperlink=value;cell.style='Hyperlink'


def details(row,*,model=None,ranks=None):
    p=row['prediction'];c=row['cohort'];a=row.get('selectedAction') or {}
    crown=row.get('crown') or {}
    owned='DF' if crown.get('dondaful_combo') else 'FC' if crown.get('full_combo') else 'Clear' if crown.get('clear') else '未知/未达成'
    daily=row.get('dailyAction') or {};challenge=row.get('challengeAction') or {}
    action=lambda value:(value.get('actionability') or {}).get('readiness')
    reasons=list(row.get('reasonCodes',[]))
    if not reasons and not row.get('selectedAction'):
        reasons=[v for item in (daily,challenge) for v in item.get('actionability',{}).get('reasonCodes',[]) if v not in ('SCORE_STABLE_SUPPORTED','SCORE_PB_SUPPORTED')]
    return [row.get('rank'),row['title'],DIFFICULTY[row['level']],row.get('star'),row['canonicalChartId'],row['viewerUrl'],
        row['currentPB'],owned,p.get('status'),p.get('dataSufficiency'),
        p.get('stableScoreEstimate'),p.get('stableGain'),p.get('predictedPB'),p.get('pbGain'),p.get('scoreCeiling'),
        p.get('reliability'),p.get('stableNeighborCount'),p.get('pbNeighborCount'),
        a.get('kind'),a.get('targetScore'),a.get('gain'),row.get('group'),action(a),action(daily),action(challenge),
        c.get('source'),c.get('playerCount'),c.get('effectiveSampleSize'),c.get('grade'),c.get('q25'),c.get('q50'),c.get('q75'),
        POSITIONS.get(c.get('currentPBPosition'),'未知'),POSITIONS.get(c.get('stableEstimatePosition'),'未知'),POSITIONS.get(c.get('predictedPBPosition'),'未知'),
        row.get('sixDimensionMatch'),row.get('technical'),reasons or '独立个人证据支持；群体位置只作参考',
        (a.get('actionability') or {}).get('reasonCodes'),
        *[(ranks or {}).get(m,{}).get(row['canonicalChartId']) for m in ('M0','M1','M2','M3')],None]


HEADERS=['本模型排名','歌曲','难度','星级','Canonical Chart ID','Viewer入口','当前PB','皇冠','预测状态','Data Sufficiency',
    'Stable Score Estimate','Stable Gain','Predicted PB','PB Gain','Core计分上限（35连打每秒）','Reliability（非成功率）',
    'Stable Neighbor Count','PB Neighbor Count','本模型目标类型','本模型建议目标','本模型目标减PB','分组','所选目标Readiness',
    '稳定目标Readiness','PB挑战Readiness','Cohort来源','Player Count','ESS','群体证据级别','Q25','Q50','Q75',
    '当前PB群体位置','稳定估计群体位置','PB估计群体位置','六维匹配证据','技术结构证据','推荐或排除说明','B4所选目标依据',
    'M0 PB排名','M1 PB排名','M2 PB排名','M3 PB排名','Owner意见（待填写）']


def main():
    parser=argparse.ArgumentParser()
    for key in ('original','report','output'):parser.add_argument('--'+key,type=Path,required=True)
    args=parser.parse_args();os.umask(0o077)
    original_hash=sha256(args.original.read_bytes()).hexdigest()
    report=json.loads(args.report.read_text());wb=load_workbook(args.original)
    originals=wb.sheetnames[:]
    if len(originals)!=14:raise ValueError('Expected original14 worksheets')
    signatures={name:signature(wb[name]) for name in originals}
    ranks={m:{r['canonicalChartId']:r['rank'] for r in rows} for m,rows in report['models'].items()}
    chosen={r['canonicalChartId']:r for r in report['models']['M3']}
    all_rows=sorted(report['fullCandidates'],key=lambda r:(ranks['M3'].get(r['canonicalChartId'],99999),r['canonicalChartId']))
    sheets=[]
    for name,rows in [('PB提升推荐',[chosen.get(r['canonicalChartId'],r) for r in all_rows])]+[(m+' PB推荐',report['models'][m]) for m in ('M0','M1','M2','M3')]:
        ws=wb.create_sheet(name);ws.append(HEADERS);sheets.append(ws)
        for row in rows:append(ws,details(row,ranks=ranks))
        ws.freeze_panes='G2'
    ws=wb.create_sheet('PB模型对照');sheets.append(ws)
    ws.append(['类型','项目／模型','值／结果','解释'])
    append(ws,['阅读说明','PB提升推荐','全部有效已玩候选；M3 Top20置顶','无推荐目标的行仍展示预测缺失或无提升原因。四张模型表是各自最终Top20。'])
    append(ws,['阅读说明','原14张表','完整保留 R1.7.2','M0 + PB 是新增功能的独立对照，不改变原M0。'])
    for k,v in report['coverage'].items():append(ws,['覆盖',k,v,'计数口径见完整JSON'])
    for model,audit in report['audit'].items():
        for key in ('eligibleCandidates','displayed','priorityActions','readyNowActions','rankChanged','added','removed'):
            append(ws,['模型',model+' '+key,audit[key],'变化相对同输入 M0 + PB；新增/移出为谱面ID'])
    for threshold,models in report['essSensitivity'].items():
        for model,value in models.items():append(ws,['ESS敏感性',f'ESS≥{threshold} / {model}',value,'相对主实验ESS≥30；不是成功概率或泛化证明'])
    for text in report['limitations']:append(ws,['限制','说明',text,None])
    for k,v in report['validation'].items():append(ws,['验收',k,v,'工程验证不等于Owner验收'])
    append(ws,['来源','完整私有JSON',str(args.report),'不提交Git'])
    for ws in sheets:
        ws.freeze_panes=ws.freeze_panes or 'A2';ws.auto_filter.ref=ws.dimensions
        ws.sheet_view.showGridLines=False;ws.row_dimensions[1].height=42
        for c in ws[1]:
            c.font=Font(name='微软雅黑',bold=True,color='FFFFFF');c.fill=PatternFill('solid',fgColor='185747');c.alignment=Alignment(wrap_text=True,vertical='center')
        for i,c in enumerate(ws[1],1):
            width=20
            if any(k in str(c.value) for k in ('歌曲','Canonical','入口')):width=28
            if any(k in str(c.value) for k in ('证据','说明','意见','解释','值／结果')):width=55
            ws.column_dimensions[get_column_letter(i)].width=width
        for cells in ws.iter_rows(min_row=2):
            ws.row_dimensions[cells[0].row].height=46
            for c in cells:
                c.alignment=Alignment(wrap_text=True,vertical='top')
                if c.row%2==0:c.fill=PatternFill('solid',fgColor='EDF7F3')
                if type(c.value) is int:c.number_format='#,##0'
                if type(c.value) is float:c.number_format='0.0%' if c.column==16 and ws.title!='PB模型对照' else '#,##0.00'
        ws.print_title_rows='1:1';ws.page_setup.orientation='landscape';ws.page_setup.fitToWidth=1;ws.page_setup.fitToHeight=0
    assert all(signature(wb[n])==signatures[n] for n in originals)
    with args.output.open('xb') as stream:wb.save(stream)
    args.output.chmod(0o600)
    checked=load_workbook(args.output)
    assert checked.sheetnames[:14]==originals and len(checked.sheetnames)==20
    assert all(signature(checked[n])==signatures[n] for n in originals)
    assert checked['PB提升推荐'].max_row==len(report['fullCandidates'])+1
    assert all(checked[m+' PB推荐'].max_row==len(report['models'][m])+1 for m in report['models'])
    assert all(c.data_type!='f' for ws in checked for cells in ws for c in cells)
    assert sha256(args.original.read_bytes()).hexdigest()==original_hash
    result=dict(original14SheetsUnchanged=True,originalFileUnchanged=True,sheets=checked.sheetnames,
        pbCandidates=len(report['fullCandidates']),path=str(args.output),sha256=sha256(args.output.read_bytes()).hexdigest())
    (args.report.parent/'excel-validation.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(result,ensure_ascii=False))


if __name__=='__main__':main()
