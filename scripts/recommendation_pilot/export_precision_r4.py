"""Export a precision review using the Owner-returned Excel package as the master."""
import argparse
import json
import os
from pathlib import Path
import sys
from xml.dom import minidom
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.dont_write_bytecode = True

from scripts.recommendation_pilot.portfolio_owner import difficulty, ranked, read_owner_workbook, review_table
from scripts.recommendation_pilot.evaluate_r172 import file_hash
from taiko_bot.portfolio.acceptance import digest


def element(node, tag):
    return node.getElementsByTagName(tag)[0]


def index_rows(document):
    return {int(row.getAttribute('r')): row for row in document.getElementsByTagName('row')}


def set_values(row, values):
    """Keep local styles intact. New strings do not alter the shared string table."""
    doc = row.ownerDocument
    for cell in row.getElementsByTagName('c'):
        column = cell.getAttribute('r').rstrip('0123456789')
        if column not in values:
            continue
        while cell.firstChild:
            cell.removeChild(cell.firstChild)
        if cell.hasAttribute('t'):
            cell.removeAttribute('t')
        value = values[column]
        if value is None:
            continue
        if isinstance(value, (float, int)):
            text_node = cell.appendChild(doc.createElement('v'))
        else:
            cell.setAttribute('t', 'inlineStr')
            text_node = cell.appendChild(doc.createElement('is')).appendChild(doc.createElement('t'))
        text_node.appendChild(doc.createTextNode(str(value)))


def renumber(row, number):
    row.setAttribute('r', str(number))
    for cell in row.getElementsByTagName('c'):
        cell.setAttribute('r', cell.getAttribute('r').rstrip('0123456789') + str(number))


def resize(document, width, end):
    for tag in ('dimension', 'autoFilter'):
        element(document, tag).setAttribute('ref', f'A1:{width}{end}')


def export(source, output, bundle, audit):
    if file_hash(source) != audit['priorWorkbook']:
        raise ValueError('review master differs from verified round-three receipt')
    current = list(review_table(bundle))
    selected = next(((c,g) for c,g in ranked(bundle,'specialist') if g['kind']=='train_accuracy_power'), None)
    history = sorted(((r['round'],cid,r) for cid,records in audit['historical'].items() for r in records),
                     key=lambda entry:entry[0])
    _,_,old = history[-1]
    if old['round'] != 3 or old['status'] != 'REJECT':
        raise ValueError('third-round rejected action required')

    from openpyxl import load_workbook
    book = load_workbook(source,read_only=True)
    try:
        index, = [i for i,row in enumerate(book['Owner Acceptance'].values,1)
                  if row[3]==old['title'] and row[8]=='REJECT' and '精度' in row[5]]
        slot = book['Owner Acceptance'][f'C{index}'].value
        specialist_index, = [i for i,row in enumerate(book['Specialized Training'].values,1) if row[0]==slot]
    finally:
        book.close()

    with ZipFile(source) as master:
        changes = {}
        def part(name):
            changes[name] = minidom.parseString(master.read(name))
            return changes[name]
        overview = index_rows(part('xl/worksheets/sheet1.xml'))
        for i,updates in {
            1:dict(B='第四轮结果'), 4:dict(B=f'{5+bool(selected)} / 6',
                 C='五项沿用已接受版本。仅标黄的精度动作待审核。' if selected else '五项沿用已接受版本。精度空缺，本轮无新动作可审核。'),
            6:dict(A='第一至三轮专项',B='2/6 → 3/6 → 5/6',C='四轮精度去向及原始意见见 Portfolio Comparison。'),
            7:dict(C=f'{2+bool(selected)} 张不同谱面直接对应弱项。'),
            8:dict(C='仅使用第三轮国行曲库归档、同一玩家输入与已提取的时序。')}.items():
            set_values(overview[i],updates)

        special = index_rows(part('xl/worksheets/sheet4.xml'))[specialist_index]
        if selected:
            card,goal = selected
            set_values(special,dict(B=card['title'],C=difficulty(card),D=goal['goal'],E=goal['reason'],
                F=goal['evidence']['summary'],G='替换第一轮已拒绝的精度目标。',H='替换第二轮已拒绝的精度目标。'))
            special.setAttribute('ht','76')
        else:
            set_values(special,dict(B='空缺',C=None,D='精度',E='没有通过整谱准入的候选。',F=None,G=None,H=None))

        compare = part('xl/worksheets/sheet6.xml')
        rows = index_rows(compare)
        prototype = rows[max(rows)]
        new_rows = []
        for number,cid,record in history:
            row = audit['evaluations'][cid]
            issues = [v for v in row['reasons'] if 'Owner' not in v and '历史' not in v]
            reason = '。'.join(issues[:2])
            new_rows.append([number,record.get('rank',slot),record['title'],difficulty(row['chart']),
                             record.get('goal','练习精度'),record['status'],record.get('note'),
                             '历史拒绝保留',reason])
        new_rows.append([4,slot,selected[0]['title'] if selected else '空缺',
                         difficulty(selected[0]) if selected else None,selected[1]['goal'] if selected else '精度',
                         'PENDING' if selected else '无新动作',None,'本轮新增' if selected else '本轮缺额',
                         selected[1]['reason'] if selected else '完整候选池没有谱面同时满足个人实绩及全曲、尾段结构要求。'])
        for number,values in enumerate(new_rows,max(rows)+1):
            row=prototype.cloneNode(True)
            renumber(row,number)
            set_values(row,dict(zip('ABCDEFGHI',values)))
            row.setAttribute('ht','65')
            prototype.parentNode.appendChild(row)
        set_values(rows[1],dict(H='当轮之后的去向'))
        resize(compare,'I',max(rows)+len(new_rows))

        sheet=part('xl/worksheets/sheet7.xml')
        rows=index_rows(sheet)
        for i,row in rows.items():
            if i==1 or i==index:
                continue
            for cell in row.getElementsByTagName('c'):
                if cell.getAttribute('r')[0] in 'IJ':
                    cell.setAttribute('s','2' if i%2==0 else '3')
        if selected:
            key,values=current[index-2]
            if key in audit['priorVerdicts'] or values[2]!=slot or values[3]!=selected[0]['title']:
                raise ValueError('review slot differs from selected new version')
            set_values(rows[index],dict(zip('ABCDEFGHIJ',values+['PENDING',None])))
            element(sheet,'dataValidation').setAttribute('sqref',f'I{index}')
        else:
            validation=element(sheet,'dataValidations')
            validation.parentNode.removeChild(validation)
            row=rows[index]
            row.parentNode.removeChild(row)
            for i in range(index+1,max(rows)+1):
                renumber(rows[i],i-1)
            resize(sheet,'J',max(rows)-1)

        # Excel also stores the AutoFilter range in a workbook-scoped defined name.
        workbook=part('xl/workbook.xml')
        ranges={'5':element(compare,'autoFilter').getAttribute('ref'),
                '6':element(sheet,'autoFilter').getAttribute('ref')}
        for name in workbook.getElementsByTagName('definedName'):
            sheet_id=name.getAttribute('localSheetId')
            if name.getAttribute('name')=='_xlnm._FilterDatabase' and sheet_id in ranges:
                prefix=name.firstChild.nodeValue.rsplit('$',1)[0]
                end=ranges[sheet_id].split(':')[1]
                name.firstChild.nodeValue=prefix+'$'+end[1:]

        core=part('docProps/core.xml')
        identifier=element(core,'dc:identifier')
        identifier.firstChild.nodeValue=digest([key for key,_ in current])
        with ZipFile(output,'x') as out:
            for info in master.infolist():
                name=info.filename
                out.writestr(info, changes[name].toxml(encoding='UTF-8') if name in changes else master.read(name))
    receipt=read_owner_workbook(bundle,output)
    if receipt['accuracy']!=audit['owner'] or receipt['round4']['newActions']!=int(bool(selected)):
        raise ValueError('fourth-round Excel readback mismatch')
    return receipt


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('source',type=Path)
    parser.add_argument('directory',type=Path)
    args=parser.parse_args()
    os.umask(0o077)
    data=lambda name:json.loads((args.directory/name).read_text())
    output=args.directory/'BOT-R2.0-第四轮精度-Owner.xlsx'
    receipt=export(args.source,output,data('portfolio.json'),data('precision-analysis.json'))
    with (args.directory/'owner-intake.json').open('x') as stream:
        json.dump(receipt,stream,ensure_ascii=False,indent=2)
    print(receipt['round4'])
