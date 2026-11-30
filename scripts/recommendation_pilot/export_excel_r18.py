"""Append R1.8 review sheets, verify every historical sheet and original bytes."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[2]));sys.dont_write_bytecode=True
from openpyxl import load_workbook
from openpyxl.styles import Font,PatternFill,Alignment
from openpyxl.utils import get_column_letter
from scripts.recommendation_pilot.export_excel_r173 import append,signature


def export(original,report_path,output):
    os.umask(0o077)
    report=json.loads(report_path.read_text());old_hash=sha256(original.read_bytes()).hexdigest()
    wb=load_workbook(original);old_names=list(wb.sheetnames);old_signatures={n:signature(wb[n]) for n in old_names}
    def sheet(name,headers):
        ws=wb.create_sheet(name);ws.append(headers);return ws
    ws=sheet('R18覆盖与限制',['类别','内容'])
    for k,v in report['coverage'].items():append(ws,[k,v])
    for k,v in report['validation'].items():append(ws,[k,v])
    for k,v in report['fusion']['audit'].items():append(ws,[k,v])
    append(ws,['V2实施状态',report['source']['v2']])
    append(ws,['留出检验',{k:v for k,v in report['independentHoldout'].items() if k!='rows'}])
    for text in report['limitations']:append(ws,['限制',text])
    ws=sheet('R18 M0至M3对照',['冻结基线','R18目标类型','新增Chart ID','移出Chart ID','保留项换位数'])
    for model,kinds in report['baselineComparison'].items():
        for kind,changes in kinds.items():append(ws,[model+' + PB',kind,changes['added'],changes['removed'],changes['retainedRankChanged']])
    ws=sheet('R18交叉验证',['Chart ID','Personal PB','状态','V1 stable','V1 PB','V1 ceiling','V1 邻居','V1可靠性 非成功率','V2 stable','V2 PB','V2 ceiling','V2 邻居','V2可靠性 非成功率','模型差异','缺失原因'])
    for r in report['crossValidation']['rows']:
        vals=[r['canonicalChartId'],r['personalPB'],r['state']]
        for m in ('V1','V2'):
            p=r['models'][m];vals += [p[k] for k in ('stableScoreEstimate','predictedPB','scoreCeiling','pbNeighborCount','reliability')]
        append(ws,vals+[r['differences'],{k:v['reasonCodes'] for k,v in r['models'].items()}])
    ws=sheet('R18全部目标',['Chart ID','模型组合','可信度','稳定原预测','稳定执行目标','稳定群体位置','稳定门控原因','PB原预测','PB执行目标','PB群体位置','PB门控原因','个人节奏匹配','历史预测质量','其他理由'])
    for chart,variants in report['fusion']['decisions'].items():
        for name,d in variants.items():
            a,b=(d['targets'][k] for k in ('stable','pb_challenge'))
            append(ws,[chart,name,d['confidence'],a['rawTarget'],a['executableTarget'],a['targetPosition'],a['reasons'],b['rawTarget'],b['executableTarget'],b['targetPosition'],b['reasons'],d['personalFit'],d['quality'],d['reasonCodes']])
    ws=sheet('R18 Top20对照',['模型组合','类型','排名','歌曲','Chart ID','真实PB','目标','可信度','A或B','B4','群体位置','链接'])
    for name,kinds in report['fusion']['models'].items():
        for kind,rows in kinds.items():
            for r in rows:append(ws,[name,kind,r['rank'],r['title'],r['canonicalChartId'],r['currentPB'],r['selectedAction']['targetScore'],r['confidence'],r['group'],r['actionability']['readiness'],r['targetPosition'],r['viewerUrl']])
    ws=sheet('R18节奏与残差',['Chart ID或组','类别','状态','12最长','16最长','24最长','12→24','24→12','混合最长','结构或残差证据'])
    for chart,r in report['rhythm'].items():
        s=r.get('summary',{});long=s.get('longestContinuousNotes',{})
        append(ws,[chart,'真实TJA结构',r['status'],long.get('12'),long.get('16'),long.get('24'),s.get('transitions12To24'),s.get('transitions24To12'),s.get('longestMixedNotes'),r.get('groups') if r['status']=='available' else r.get('reason')])
    for group,r in report['personalRhythmProfile']['groups'].items():append(ws,[group,'V1匹配对照残差',r['status'],None,None,None,None,None,None,{k:v for k,v in r.items() if k not in ('trainObservations','holdoutObservations')}])
    for group,r in report['v2PersonalRhythmProfile']['groups'].items():append(ws,[group,'V2匹配对照残差',r['status'],None,None,None,None,None,None,{k:v for k,v in r.items() if k not in ('trainObservations','holdoutObservations')}])
    ws=sheet('R18留出案例',['Chart ID','歌曲家族','实际PB','V2预测PB 严格留出','残差 Actual-Predicted','节奏型'])
    for r in report['independentHoldout']['rows']:append(ws,[r[k] for k in ('canonicalChartId','familyId','actualPB','predictedPB','residual','groups')])
    ws=sheet('R18 NEKO局部',['类型','节奏或转换','小节','起始秒','结束秒','音符数','完整结构'])
    neko=report['rhythm'].get('song:1096:course:5',{})
    for s in neko.get('segments',[]):append(ws,['节奏段',s['subdivision'],s['measures'],s['start']['seconds'],s['end']['seconds'],s['noteCount'],s])
    for t in neko.get('transitions',[]):append(ws,['转换',f"{t['fromSubdivision']}→{t['toSubdivision']}",t['at']['measure'],t['start']['seconds'],t['end']['seconds'],None,t])
    for m in neko.get('mixedPatterns',[]):append(ws,['混合',m['subdivisions'],m['measures'],m['start']['seconds'],m['end']['seconds'],m['noteCount'],m])
    cross={c['canonicalChartId']:c for c in report['crossValidation']['rows']}
    ws=sheet('R18 Owner Review',['歌曲','Chart ID','实际PB','模型预测','群体统计','技术结构证据','Full决策','Owner判断 待填','实际观察或原因 待填','链接'])
    for chart,c in report['ownerReview'].items():
        r=c.get('row') or {};p=r.get('prediction',{});d=(c.get('decisions') or {}).get('Full Model',{})
        append(ws,[r.get('title'),chart,r.get('currentPB'),{m:{k:cross.get(chart,{}).get('models',{}).get(m,{}).get(k) for k in ('stableScoreEstimate','predictedPB')} for m in ('V1','V2')},r.get('cohort'),(c.get('rhythm') or {}).get('summary'),d,None,None,r.get('viewerUrl')])
    for ws in list(wb)[len(old_names):]:
        ws.freeze_panes='A2';ws.auto_filter.ref=ws.dimensions;ws.sheet_view.showGridLines=False
        for c in ws[1]:c.font=Font(bold=True,color='FFFFFF');c.fill=PatternFill('solid',fgColor='185747')
        for i in range(1,ws.max_column+1):ws.column_dimensions[get_column_letter(i)].width=26 if i<ws.max_column else 65
        for cells in ws:
            for c in cells:c.alignment=Alignment(wrap_text=True,vertical='top')
    assert all(signature(wb[n])==old_signatures[n] for n in old_names)
    with output.open('xb') as stream:wb.save(stream)
    output.chmod(0o600);checked=load_workbook(output)
    assert checked.sheetnames[:len(old_names)]==old_names
    assert all(signature(checked[n])==old_signatures[n] for n in old_names)
    assert all(c.data_type!='f' for ws in list(checked)[len(old_names):] for row in ws for c in row)
    assert sha256(original.read_bytes()).hexdigest()==old_hash
    result=dict(originalFileUnchanged=True,historicalSheetsUnchanged=len(old_names),sheets=checked.sheetnames,
        sha256=sha256(output.read_bytes()).hexdigest(),output=str(output))
    (output.parent/'excel-validation.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    return result


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    for key in ('original','report','output'):parser.add_argument('--'+key,type=Path,required=True)
    args=parser.parse_args();print(json.dumps(export(args.original,args.report,args.output),ensure_ascii=False))
