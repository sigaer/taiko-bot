"""Private Phase 2 workbook and decision reports. Preserve the two accepted worksheets."""
import argparse
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from xml.etree import ElementTree
from zipfile import ZipFile
from openpyxl import load_workbook
from openpyxl.styles import PatternFill, Protection
from openpyxl.worksheet.datavalidation import DataValidation

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
sys.dont_write_bytecode=True
from scripts.recommendation_pilot.export_portfolio_r20 import setup,style,text_row,goal_sheet
from scripts.recommendation_pilot.portfolio_owner import HEADER,SHEETS,difficulty,ranked,review_table,read_owner_workbook
from scripts.recommendation_pilot.report_phase2 import KINDS,fmt,source_ids,goal_lines,specialist_report,stimulus_report,crown_report
from taiko_bot.portfolio.acceptance import digest
from taiko_bot.portfolio.bot import LABELS


def overview(book,bundle,tech,ledger):
    ws=setup(book,'Overview',['范围','动作','目标','已审核','已接受','接受率','门槛','结论'],[28,12,12,13,13,15,12,22])
    for i,m in enumerate(SHEETS,2):
        data=tech['diagnostics']['modules'][m]
        ws.append([LABELS[m],data['filled'],data['quota']])
        terms=[f'COUNTIFS(\'Owner Acceptance\'!B:B,A{i},\'Owner Acceptance\'!I:I,"{v}")' for v in ('ACCEPT','ADJUST','REJECT')]
        ws[f'D{i}']='='+'+'.join(terms)
        ws[f'E{i}']='='+terms[0]
        ws[f'F{i}']=f'=IF(D{i}=0,"",E{i}/D{i})'
    for i,start,end,quota,threshold,label in ((6,2,3,20,.6,'当前 A 组'),(7,4,5,12,.5,'当前 B 组')):
        ws.append([label,f'=SUM(B{start}:B{end})',quota,f'=SUM(D{start}:D{end})',f'=SUM(E{start}:E{end})',
                   f'=IF(D{i}=0,"",E{i}/D{i})',threshold,
                   f'=IF(OR(B{start}<>C{start},B{end}<>C{end},D{i}<>C{i}),"Pending",IF(E{i}>=C{i}*G{i},"Passed","Failed"))'])
    for group in ('A','B'):
        g=ledger['round1'][group]
        ws.append(['第一轮 '+group+' 组',g['reviewed'],None,g['reviewed'],g['accepted'],g['rate']])
    inherited=[v for v in ledger['versions'].values() if v['source']=='inherited']
    accepted=sum(v['initialStatus']=='ACCEPT' for v in inherited)
    ws.append(['第二轮新版本',ledger['round2']['newActions'],None,f'=D6+D7-{len(inherited)}',
               f'=E6+E7-{accepted}','=IF(D10=0,"",E10/D10)'])
    for i in range(2,11):
        ws[f'F{i}'].number_format=ws[f'G{i}'].number_format='0.0%'
    for label,desc in (
        ('审核方法','请在 Owner Acceptance 的黄色单元格中审核本轮新增或实质变更的动作。灰色已审核行沿用历史结论。'),
        ('接受率','接受数 ÷ 已审核数。ADJUST、REJECT 计入分母。组内未填满或未评完时，门槛保持 Pending。'),
        ('专项覆盖',f"共 {tech['diagnostics']['modules']['specialist']['weak_charts']} 张不同谱面直接对应当前弱项。"),
        ('数据范围',f"授权 Publication 第 {tech['inputs']['publication']['sequence']} 版；两个冻结工作表保留第一轮排序与内容。")):
        ws.append([label,desc])
        ws.merge_cells(start_row=ws.max_row,start_column=2,end_row=ws.max_row,end_column=8)
    style(ws,False)


def comparison(book,bundle,tech,ledger):
    ws=setup(book,'Portfolio Comparison',['对照项目','范围 / 歌曲','结果','解释'],[26,41,38,77])
    diag=tech['diagnostics']['modules']
    d=diag['specialist']['module_details']
    for dim,row in d['diagnosis'].items():
        v=[fmt(r['relativeDeficit'],True) if r else '无同名轴' for r in (row['v1'],row['v2'])]
        text_row(ws,['弱项诊断',row['label'],f'V1 {v[0]} / V2 {v[1]}',row['explanation']+'，信心'+row['confidence']])
    retrieval=d['retrieval']
    for key,label in (('v1','Rating V1 Specialist'),('v2','Rating V2 Specialist'),('structure','国行谱面结构')):
        text_row(ws,['专项检索',label,f'{len(source_ids(retrieval[key]))} 张','按完整来源合并，再评估适配度'])
    text_row(ws,['专项准入',f"并集 {len(retrieval['combined'])} 张",
                 f"合格 {len(retrieval['eligible'])} 张",
                 f"合格原榜 {len(retrieval['retained'])} 张，新发现 {len(retrieval['newlyDiscovered'])} 张"])
    for kind,row in diag['crown']['module_details']['pools'].items():
        text_row(ws,['皇冠组合',KINDS[kind],f"候选 {row['candidate']} · 准入 {row['admitted']}",
                     f"最终入选 {row['selected']} 张"])
    for r in diag['crown']['module_details']['accepted_reserves']:
        text_row(ws,['原 DF 候补',r['title'],'ACCEPT','继续保留在合格候选池'])
    for c in bundle['cards']:
        if len(c['goals'])>1:
            text_row(ws,['同谱多目标',c['title']+' · '+difficulty(c),' / '.join(LABELS[g['module']] for g in c['goals']),
                         ' / '.join(g['goal'] for g in c['goals'])])
    style(ws)


def acceptance_sheet(book,bundle,history, *, inherited_note='沿用第一轮审核'):
    sheet=setup(book,'Owner Acceptance',HEADER,[7,12,8,35,15,30,14,14,18,42])
    ids=[]
    by_id={v['id']:v for v in history['versions'].values()}
    editable=[]
    for key,head in review_table(bundle):
        r=by_id[key]
        ids.append(key)
        text_row(sheet,[*head,r['initialStatus'],inherited_note if r['source']=='inherited' else None])
        if r['source']==f"round{bundle.get('reviewRound',2)}":
            editable.append(sheet.max_row)
    book.properties.identifier=digest(ids)
    validation=DataValidation(type='list',formula1='"PENDING,ACCEPT,ADJUST,REJECT"',allow_blank=False)
    validation.showErrorMessage=True
    validation.error='请选择四种审核状态之一。'
    sheet.add_data_validation(validation)
    style(sheet)
    for i in editable:
        validation.add(f'I{i}')
        for col in ('I','J'):
            sheet[f'{col}{i}'].protection=Protection(locked=False)
            sheet[f'{col}{i}'].fill=PatternFill('solid',fgColor='FFF0C7')
    sheet.protection.sheet=True


def preserve_accepted_sheets(original,workbook,indices=(2,3)):
    # openpyxl adds a default A1 selection when reading a split pane without one.
    # Verify everything else before restoring the two original worksheet parts.
    frozen={f'xl/worksheets/sheet{i}.xml' for i in indices}
    restored=workbook.with_suffix('.tmp')
    with ZipFile(original) as before,ZipFile(workbook) as generated,ZipFile(restored,'w') as after:
        for info in generated.infolist():
            contents=generated.read(info)
            if info.filename in frozen:
                original_xml=before.read(info.filename)
                expected=ElementTree.fromstring(original_xml)
                actual=ElementTree.fromstring(contents)
                old=expected.findall('.//{*}selection')
                new=actual.findall('.//{*}selection')
                for src,dst in zip(old,new,strict=True):
                    for attr in ('activeCell','sqref'):
                        if attr not in src.attrib and dst.get(attr)=='A1':
                            dst.attrib.pop(attr)
                if ElementTree.tostring(actual)!=ElementTree.tostring(expected):
                    raise ValueError('frozen worksheet content changed')
                contents=original_xml
            after.writestr(info,contents)
    restored.replace(workbook)


def emit(stage,root,base):
    def read(name):
        return json.loads((root/name).read_text())
    bundle,tech,history,stimuli=(read(n) for n in ('portfolio.json','technical.json','review-history.json','training-stimuli.json'))
    archive=json.loads((base/'portfolio.json').read_text())
    original=base/'BOT-R2.0-Owner.xlsx'
    book=load_workbook(original)
    for ws in list(book):
        if ws.title not in ('Stable PB','Stable FLAG'):
            book.remove(ws)
    overview(book,bundle,tech,history)
    book.move_sheet('Overview',-2)
    for m in ('specialist','crown'):
        goal_sheet(book,m,bundle)
    comparison(book,bundle,tech,history)
    acceptance_sheet(book,bundle,history)
    out=stage/'BOT-R2.0-Phase2-Owner.xlsx'
    book.save(out)
    preserve_accepted_sheets(original,out)
    with ZipFile(original) as before,ZipFile(out) as after:
        for index in (2,3):
            part=f'xl/worksheets/sheet{index}.xml'
            if before.read(part)!=after.read(part):
                raise ValueError('frozen worksheet changed on export')
    result=read_owner_workbook(bundle,out)
    if result['accuracy']!=history['active'] or result['round2']!=history['round2']:
        raise ValueError('workbook verdicts differ from versioned Owner ledger')
    pages=read('bot-pages.json')
    reports={'recommendations.md':goal_lines(bundle),
             'specialist-comparison.md':specialist_report(tech,archive,history),
             'training-report.md':stimulus_report(tech,stimuli,archive,bundle),
             'achievement-comparison.md':crown_report(tech),
             'bot-preview.txt':[cmd+'\n'+text+'\n' for cmd,text in pages.items()]}
    for filename,lines in reports.items():
        (stage/filename).write_text('\n'.join(lines)+'\n')
    for key,filename in (('specialist','specialist-candidates.json'),('crown','achievement-candidates.json')):
        value=tech['diagnostics']['modules'][key]['module_details']
        (stage/filename).write_text(json.dumps(value,ensure_ascii=False,allow_nan=False,separators=(',',':'))+'\n')
    print(json.dumps(dict(sheets=book.sheetnames,frozenSheetXML='exact',groups=result['accuracy']['groups'],
                          newVersions=result['round2'],botPages=len(pages)),ensure_ascii=False))


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('private_directory',type=Path)
    parser.add_argument('original_directory',type=Path)
    args=parser.parse_args()
    root=args.private_directory.resolve()
    os.umask(0o077)
    if root.is_relative_to(ROOT) or root.stat().st_mode & 0o077 or root==args.original_directory.resolve():
        raise ValueError('separate private output directory required')
    with TemporaryDirectory(dir=root) as work:
        stage=Path(work)
        emit(stage,root,args.original_directory)
        files=list(stage.iterdir())
        if any((root/p.name).exists() for p in files):
            raise FileExistsError('prior Owner delivery exists')
        for p in files:
            p.rename(root/p.name)


if __name__=='__main__':
    main()
