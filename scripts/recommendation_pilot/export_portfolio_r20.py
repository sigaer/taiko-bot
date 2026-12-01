"""Export a private, seven-sheet Owner workbook and four ranked lists."""
import argparse
import json
from math import ceil
import os
from pathlib import Path
import sys
import unicodedata
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

ROOT = Path(__file__).resolve().parents[2]
sys.dont_write_bytecode = True
sys.path.insert(0,str(ROOT))
from scripts.recommendation_pilot.portfolio_owner import (
    DIMS, HEADER, SHEETS, difficulty, ranked, read_owner_workbook, review_table)
from taiko_bot.portfolio.acceptance import digest
from taiko_bot.portfolio.bot import LABELS


def text_row(sheet, values):
    sheet.append(values)
    for cell in sheet[sheet.max_row]:
        if cell.data_type == 'f':  # Titles, notes and chart-derived text are literals.
            cell.data_type = 's'


def setup(book, title, headings, widths):
    sheet = book.create_sheet(title)
    text_row(sheet,headings)
    sheet.freeze_panes = 'B2'
    sheet.sheet_view.showGridLines = False
    for index,width in enumerate(widths,1):
        sheet.column_dimensions[get_column_letter(index)].width=width
    for cell in sheet[1]:
        cell.font = Font(color='FFFFFF',bold=True)
        cell.fill = PatternFill('solid',fgColor='174D55')
    sheet.row_dimensions[1].height=29
    return sheet


def style(sheet, filtering=True):
    if filtering:
        sheet.auto_filter.ref = sheet.dimensions
    for row in sheet.iter_rows(min_row=2):
        lines = 1
        for cell in row:
            cell.alignment = Alignment(vertical='center',wrap_text=True)
            if cell.row%2==0:
                cell.fill=PatternFill('solid',fgColor='EDF5F4')
            if cell.data_type=='s':
                v=cell.value or ''
                units=sum(2 if unicodedata.east_asian_width(ch) in ('F','W') else 1 for ch in v)
                width=sheet.column_dimensions[cell.column_letter].width
                lines=max(lines,ceil(units/max(5,width-2)))
        sheet.row_dimensions[row[0].row].height=min(115, max(30, lines*15+8))


def overview(book, tech, bundle):
    ws=setup(book,'Overview',['模块 / 组','推荐数','目标数','已审核','接受','接受率','门槛','结论'],
             [26,13,13,13,13,13,13,24])
    for i,(module,name) in enumerate(SHEETS.items(),2):
        data=tech['diagnostics']['modules'][module]
        ws.append([LABELS[module],data['filled'],data['quota']])
        criterion=f"'Owner Acceptance'!B:B,A{i}"
        terms=[f'COUNTIFS({criterion},\'Owner Acceptance\'!I:I,"{status}")'
               for status in ('ACCEPT','ADJUST','REJECT')]
        ws[f'D{i}']='='+'+'.join(terms)
        ws[f'E{i}']=f'=COUNTIFS({criterion},\'Owner Acceptance\'!I:I,"ACCEPT")'
        ws[f'F{i}']=f'=IF(D{i}=0,"",E{i}/D{i})'
        ws[f'H{i}']='模块诊断'
    for i,start,end,target,minimum in ((6,2,3,20,12),(7,4,5,12,6)):
        ws.append([('A · PB + FLAG' if i==6 else 'B · 专项 + 皇冠'),f'=SUM(B{start}:B{end})',target,
                   f'=SUM(D{start}:D{end})',f'=SUM(E{start}:E{end})',f'=IF(D{i}=0,"",E{i}/D{i})',minimum/target,
                   f'=IF(OR(B{start}<>C{start},B{end}<>C{end},D{i}<>C{i}),"Pending",IF(E{i}>={minimum},"Passed","Failed"))'])
    for i in range(2,8):
        ws[f'F{i}'].number_format=ws[f'G{i}'].number_format='0%'
    diag=tech['diagnostics']['modules']['specialist']
    for label,note in (
        ('审核方法','请在 Owner Acceptance 逐行选择 ACCEPT、ADJUST、REJECT 或 PENDING，修改建议可写在最后一列。'),
        ('接受率','接受数 ÷ 已审核数。ADJUST 计入已审核，修订版本经 Owner 明确接受后计入接受数。'),
        ('当前回放',f"Publication 第 {tech['sources']['latest_sequence']} 版，{len(bundle['cards'])} 张谱面卡。"),
        ('专项弱项','、'.join(DIMS[d] for d in diag['module_details'].get('weakDimensions',()))+
                       f"；直接对应 {diag['weak_charts']} 张不同谱面。"),
        ('交付状态','代码验收 Passed；推荐适切性验证 Pending；Owner 验收 Pending。')):
        ws.append([label,note])
        ws.merge_cells(start_row=ws.max_row,start_column=2,end_row=ws.max_row,end_column=8)
    style(ws,False)


def goal_sheet(book, module, bundle):
    extra = {'pb':'个人估计与群体位置', 'flag':'正式分数线', 'specialist':'弱项对应', 'crown':'目标类型'}[module]
    ws=setup(book,SHEETS[module],['序位','歌曲','谱面','当前状态','推荐动作',extra,
            '可选挑战' if module=='pb' else '信心','依据'],[8,36,13,24,24,46,14,64])
    for card,g in ranked(bundle,module):
        ev=g['evidence']
        if module=='pb':
            cohort=ev['details']['cohort']
            models=ev['details']['models']
            numeric=lambda n: '—' if n is None else f'{n:,.0f}'
            detail=(f"V1 PB {numeric(models['V1']['pb'])} / V2 PB {numeric(models['V2']['pb'])} · "
                    f"同组 Q25 / Q50 / Q75 为 {' / '.join(numeric(cohort[k]) for k in ('q25','q50','q75'))}")
            basis=f"{g['reason']} {ev['summary']}，信心 {ev['confidence']}。"
        else:
            detail={'flag':g['target'],'specialist':'、'.join(DIMS[d] for d in g['weak_dimensions']) or '其他训练机会',
                    'crown':g['goal']}[module]
            basis=g['reason']+' '+ev['summary']
        text_row(ws,[g['rank'],card['title'],difficulty(card),g['status'],g['goal'],detail,
                     g['challenge'] if module=='pb' else ev['confidence'],basis])
    style(ws)


def comparison(book,bundle,tech):
    ws=setup(book,'Portfolio Comparison',['对照','谱面 / 指标','入选或保留','变化 / 依据'],[31,45,38,80])
    shared=[c for c in bundle['cards'] if len(c['goals'])>1]
    text_row(ws,['跨模块合卡','共 '+str(len(shared))+' 张','各动作独立审核',
                 f"去除完全重复动作 {len(tech['diagnostics']['duplicate_pairs_removed'])} 条"])
    for card in shared:
        text_row(ws,['同谱多目标',card['title']+' · '+difficulty(card),
                    '、'.join(LABELS[g['module']] for g in card['goals']),
                    ' / '.join(g['goal'] for g in card['goals'])])
    pb=tech['comparisonPB']
    text_row(ws,['R1.9.1 → R2.0','稳定 PB 前十',f"保留 {pb['overlap']} 张",f"入选目标分变化 {pb['changedSelectedTargets']} 项"])
    chart_name=lambda c: tech['charts'][c]['title']+' · '+difficulty(tech['charts'][c])
    spec=tech['diagnostics']['modules']['specialist']['module_details'].get('comparison',{})
    for key,label in (('legacyToSix','V1 弱项六首摘录 → 六维'),('sixToRhythm','六维 → 六维加节奏'),
                      ('fullLegacyToSix','原 V1 六维完整榜 → 六维'),('fullLegacyToRhythm','原 V1 六维完整榜 → 六维加节奏')):
        if key in spec:
            row=spec[key]
            text_row(ws,[label,f"保留 {row['overlap']}，新增 {len(row['new'])}，未入选 {len(row['removed'])}",
                         '、'.join(map(chart_name,row['retained'])) or '无',
                         '本轮新增：'+('、'.join(map(chart_name,row['new'])) or '无')])
    for key,label in (('legacyFeatures','原 V1 弱项六首摘录'),('sixFeatures','R2.0 六维'),('rhythmFeatures','R2.0 六维加节奏')):
        for row in spec.get(key,[]):
            if key=='legacyFeatures':
                axis='、'.join(DIMS[d] for d in row['dimensions'])
                basis='，'.join(f'{k} {v}' for k,v in row['supportedIndicators'].items()) or '无已绑定谱面特征'
            else:
                axis=DIMS[row['dimension']]+(' · 弱项' if row['weak'] else '')
                basis=f"{row['indicator']} {row['value']}，需求 / 能力 {row['ratio']:.0%}。{row['pattern']}"
            text_row(ws,[label,chart_name(row['chart']),axis,basis])
    style(ws)


def lists(bundle,tech):
    lines=['# BOT-R2.0 歌曲推荐','',f"授权 Publication 第 {tech['sources']['latest_sequence']} 版。分数使用 20 击/秒参考。",'']
    for module,title in SHEETS.items():
        lines.extend([f'## {title}',''])
        for c,g in ranked(bundle,module):
            challenge=f"；可选挑战 {g['challenge']:,} 分" if g['challenge'] else ''
            score=f"（分数线 {g['target']:,}）" if module=='flag' else ''
            lines.append(f"{g['rank']}. **{c['title']}** · {difficulty(c)} · {g['status']} → {g['goal']}{score}{challenge}。"
                         f" {g['reason']} {g['evidence']['summary']}（信心 {g['evidence']['confidence']}）。")
        lines.append('')
    lines.extend(['## 组合卡片',''])
    for c in bundle['cards']:
        goals=[f"{LABELS[g['module']]} · {g['goal']}" for g in c['goals']]
        lines.append(f"- **{c['title']}** · {difficulty(c)} — "+' / '.join(goals))
    lines.extend(['','## 对照与覆盖',''])
    details=tech['diagnostics']['modules']['specialist']['module_details']
    for key,name in (('fullLegacyToSix','Rating V1 六张原榜合并 → R2.0 六维'),
                     ('sixToRhythm','R2.0 六维 → 六维加节奏'),
                     ('fullLegacyToRhythm','Rating V1 六张原榜合并 → 六维加节奏')):
        comparison=details.get('comparison',{}).get(key)
        if comparison:
            lines.extend([f'### {name}',''])
            for field,label in (('retained','保留'),('new','新增'),('removed','未入选')):
                names=[tech['charts'][c]['title']+' · '+difficulty(tech['charts'][c]) for c in comparison[field]]
                lines.append(f"- {label} {len(names)} 张。"+('、'.join(names) or '无'))
            lines.append('')
    return '\n'.join(lines)+'\n'


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('private_directory',type=Path)
    args=parser.parse_args()
    root=args.private_directory.resolve()
    os.umask(0o077)
    if root.is_relative_to(ROOT) or root.stat().st_mode & 0o077:
        raise ValueError('external private directory required')
    bundle=json.loads((root/'portfolio.json').read_text())
    tech=json.loads((root/'technical.json').read_text())
    out=root/'BOT-R2.0-Owner.xlsx'
    if out.exists() or (root/'recommendations.md').exists():
        raise FileExistsError('Owner delivery already exists')
    book=Workbook()
    book.remove(book.active)
    book.properties.title='BOT-R2.0 歌曲推荐审核'
    book.properties.identifier=digest([key for key,_ in review_table(bundle)])
    overview(book,tech,bundle)
    for module in SHEETS:
        goal_sheet(book,module,bundle)
    comparison(book,bundle,tech)
    sheet=setup(book,'Owner Acceptance',HEADER,[6,12,8,35,12,25,12,12,18,45])
    for _,values in review_table(bundle):
        text_row(sheet,[*values,'PENDING',None])
    validation=DataValidation(type='list',formula1='"PENDING,ACCEPT,ADJUST,REJECT"',allow_blank=False)
    validation.showErrorMessage=True
    validation.error='请选择四个审核状态之一。'
    sheet.add_data_validation(validation)
    validation.add(f'I2:I{max(2,sheet.max_row)}')
    style(sheet)
    for row in sheet.iter_rows(min_row=2,min_col=9,max_col=10):
        for cell in row:
            cell.fill=PatternFill('solid',fgColor='FFF0C7')
    book.save(out)
    report=read_owner_workbook(bundle,out)
    if report['accuracy']!=tech['accuracy']:
        raise ValueError('exported workbook and real replay verdicts differ')
    (root/'recommendations.md').write_text(lists(bundle,tech))
    print(json.dumps(dict(sheets=book.sheetnames, reviewRows=len(report['verdicts']),
                          acceptance=report['accuracy']['groups']),ensure_ascii=False))


if __name__=='__main__':
    main()
