"""Private Owner workbook with the two earlier rounds alongside the new specialist decisions."""
import argparse
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile
from openpyxl import load_workbook
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
sys.dont_write_bytecode=True

from scripts.recommendation_pilot.export_phase2 import acceptance_sheet,preserve_accepted_sheets
from scripts.recommendation_pilot.export_portfolio_r20 import setup,style,text_row
from scripts.recommendation_pilot.portfolio_owner import difficulty,ranked,read_owner_workbook
from scripts.recommendation_pilot.evaluate_specialist_v2 import checked_file
from taiko_bot.portfolio.specialist_v2 import LABELS


def old_comparison(tech):
    selected=dict(tech['selected'])
    records=sorted(((cid,r) for cid,history in tech['historical'].items() for r in history),
                   key=lambda item:(item[1]['round'],item[1]['rank']))
    for cid,r in records:
        axis=r['kind'].removeprefix('train_')
        axes=tech['evaluations'].get(cid,{})
        row=axes.get(axis)
        if selected.get(cid)==axis:
            disposition='保留谱面及训练方向，改用 V2 依据'
        elif cid in selected:
            disposition='保留谱面，改练'+LABELS[selected[cid]]
        else:
            disposition='本轮移出'
        if row:
            reason=row.get('evidence','') if row['eligible'] else '。'.join(row['reasons'])
        else:
            reason='原动作「大歌力」属于 V1，V2 原生六维没有这个训练方向。' if axis=='big_song' else '当前缺少该维度资料。'
        if cid not in selected:
            other='、'.join(LABELS[d] for d,v in axes.items() if v['eligible'])
            reason+=(' 本轮通过准入的候补方向为'+other+'。') if other else ' 其他方向也未通过本轮准入。'
        yield [r['round'],r['rank'],r['title'],difficulty(r),r['goal'],r['status'],r['note'],disposition,reason]


def comparisons(tech, cid, axis):
    result=[]
    records=[r for rows in tech['historical'].values() for r in rows]
    for rnd in (1,2):
        matches=[r for r in tech['historical'].get(cid,[]) if r['round']==rnd]
        if matches:
            r=matches[0]
            text=f"保留《{r['title']}》，当时目标为{r['goal']}（{r['status']}）。"
            if r['note']:
                text+=' 当时备注：'+r['note']+'。'
            if axis=='stamina' and r['status']=='ADJUST':
                hand=tech['evaluations'][cid]['speed']
                text+=' 手速复核：'+(hand.get('evidence','') if hand['eligible'] else '。'.join(hand['reasons']))
        else:
            alternatives=[r for r in records if r['round']==rnd and r['kind']=='train_'+axis]
            if alternatives:
                text='该轮同方向为'+'、'.join(f"《{r['title']}》（{r['status']}）" for r in alternatives)+'。本谱当轮未入选。'
            elif axis=='burst':
                text='当轮未单列爆发，本谱未入选。'
            else:
                text='当轮未选本谱或同方向的专项。'
        result.append(text)
    return result


def emit(stage,root,round2):
    bundle=json.loads((root/'portfolio.json').read_text())
    tech=json.loads((root/'specialist-review.json').read_text())
    template=checked_file(round2,'BOT-R2.0-Phase2-Owner.xlsx')
    book=load_workbook(template)
    for name in ('Overview','Specialized Training','Portfolio Comparison','Owner Acceptance'):
        del book[name]
    overview=setup(book,'Overview',['范围','第三轮结果','审核说明'],[24,56,85])
    diag=tech['diagnostics']['modules']
    for label,m in [('Stable PB','pb'),('Stable FLAG','flag'),('专项','specialist'),('皇冠','crown')]:
        note='沿用第二轮已接受的动作、内容与顺序。' if m!='specialist' else '请在 Owner Acceptance 页标黄的单元格中审核本轮版本。'
        text_row(overview,[label,f"{diag[m]['filled']} / {diag[m]['quota']}",note])
    text_row(overview,['第一、二轮专项','2/6 → 3/6','第三轮独立审核。旧版逐曲结论和备注见 Portfolio Comparison。'])
    text_row(overview,['V2 相对弱项','、'.join(LABELS[d] for d in tech['weak']),f"本轮有 {diag['specialist']['weak_charts']} 张不同谱面直接对应弱项。"])
    text_row(overview,['输入与适用范围',f"授权 Publication 第 {tech['publication']} 版",'谱面使用可核验的国行曲库及已提取的演奏时序。'])
    style(overview)
    ws=setup(book,'Specialized Training',['序位','歌曲','谱面','目标','训练依据','个人适配','与第一轮相比','与第二轮相比'],
             [8,34,13,22,82,41,57,65])
    newrows=[]
    for c,g in ranked(bundle,'specialist'):
        axis=g['kind'].removeprefix('train_')
        old=comparisons(tech,c['chart_id'],axis)
        record=[g['rank'],c['title'],difficulty(c),g['goal'],g['reason'],g['evidence']['summary'],*old]
        newrows.append(record)
        text_row(ws,record)
    style(ws)
    past=list(old_comparison(tech))
    ws=setup(book,'Portfolio Comparison',['轮次','当轮序位','歌曲','谱面','历史目标','Owner 结论','Owner 原话','第三轮去向','保留或移出依据'],
             [8,12,35,13,28,16,63,38,95])
    for row in past:
        text_row(ws,row)
    style(ws)
    acceptance_sheet(book,bundle,{'versions':bundle['reviewVersions']},inherited_note='沿用已审核的原版本')
    order=['Overview','Stable PB','Stable FLAG','Specialized Training','FC-DF-Clear','Portfolio Comparison','Owner Acceptance']
    for index,name in enumerate(order):
        book.move_sheet(name,index-book.sheetnames.index(name))
    workbook=stage/'BOT-R2.0-第三轮专项-Owner.xlsx'
    book.save(workbook)
    preserve_accepted_sheets(template,workbook,indices=(2,3,5))
    with ZipFile(template) as before,ZipFile(workbook) as after:
        for i in (2,3,5):
            name=f'xl/worksheets/sheet{i}.xml'
            if before.read(name)!=after.read(name):
                raise ValueError('frozen worksheet changed')
    read=read_owner_workbook(bundle,workbook)
    if read['accuracy']!=tech['accuracy'] or read['round3']['newActions']!=sum(1 for v in bundle['reviewVersions'].values() if v['source']=='round3'):
        raise ValueError('workbook intake mismatch')
    lines=['# 第三轮专项与前两轮对照','']
    for rank,title,chart,goal,reason,summary,r1,r2 in newrows:
        lines.extend([f'## {rank}. {title} · {chart}','','**'+goal+'**。'+reason+' '+summary+'。','',
                      '- 第一轮：'+r1,'- 第二轮：'+r2,''])
    lines.extend(['## 逐曲历史去向',''])
    for rnd,rank,title,chart,goal,status,note,disposition,reason in past:
        lines+= [f'- 第{rnd}轮《{title}》 · {chart} · {goal} · {status}。{disposition}。{reason}']
    (stage/'三轮逐曲对照.md').write_text('\n'.join(lines)+'\n')
    print(json.dumps(dict(frozenSheets=3,historyRows=len(past),round3=read['round3']),ensure_ascii=False))


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('private_directory',type=Path)
    parser.add_argument('round2',type=Path)
    args=parser.parse_args()
    root=args.private_directory.resolve()
    os.umask(0o077)
    if root.is_relative_to(ROOT) or root.stat().st_mode & 0o077:
        raise ValueError('private output directory required')
    with TemporaryDirectory(dir=root) as work:
        stage=Path(work)
        emit(stage,root,args.round2)
        files=list(stage.iterdir())
        if any((root/p.name).exists() for p in files):
            raise FileExistsError('prior Owner delivery exists')
        for p in files:
            p.rename(root/p.name)
