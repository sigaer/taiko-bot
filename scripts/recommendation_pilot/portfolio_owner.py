"""Owner review workbook schema and revision-bound verdict intake (private files only)."""
import argparse
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
sys.dont_write_bytecode = True
from taiko_bot.portfolio.acceptance import digest, metrics, review_rows, STATUSES
from taiko_bot.portfolio.bot import COURSES, LABELS

SHEETS = {'pb':'Stable PB', 'flag':'Stable FLAG', 'specialist':'Specialized Training', 'crown':'FC-DF-Clear'}
DIMS = dict(big_song='大歌力', stamina='体力', speed='高速处理', accuracy_power='精度力', rhythm='节奏处理', complex='复合处理')
HEADER = ['组','模块','序位','歌曲','谱面','建议动作','目标分','可选挑战','Owner 结论','调整意见']


def ranked(bundle, module):
    return sorted(((card,goal) for card in bundle['cards'] for goal in card['goals']
                   if goal['module']==module), key=lambda pair:pair[1]['rank'])


def difficulty(card):
    return COURSES[card['course']]+(f" ★{card['stars']}" if card['stars'] is not None else '')


def review_table(bundle):
    identity = {(row['module'],row['chart_id']):row['id'] for row in review_rows(bundle)}
    for module in SHEETS:
        for card, goal in ranked(bundle,module):
            values = ['A' if module in ('pb','flag') else 'B',LABELS[module],goal['rank'],card['title'],
                      difficulty(card),goal['goal'],goal['target'],goal['challenge']]
            yield identity[module,card['chart_id']], values


def read_owner_workbook(bundle, path):
    from openpyxl import load_workbook
    book = load_workbook(path,read_only=True,data_only=False)
    expected = list(review_table(bundle))
    if book.properties.identifier != digest([key for key,_ in expected]):
        raise ValueError('workbook belongs to a different recommendation revision')
    sheet = book['Owner Acceptance']
    rows = list(sheet.values)
    if rows[0] != tuple(HEADER) or len(rows) != len(expected)+1:
        raise ValueError('Owner review row count or columns changed')
    verdicts, notes = {}, {}
    for row,(key,values) in zip(rows[1:],expected):
        if tuple(values) != row[:8] or row[8] not in STATUSES:
            raise ValueError('invalid review status or modified action identity')
        verdicts[key] = row[8]
        if row[9]:
            notes[key] = str(row[9])
    book.close()
    result=dict(verdicts=verdicts,notes=notes,accuracy=metrics(review_rows(bundle),verdicts))
    if 'reviewVersions' in bundle:
        new=[]
        for revision in bundle['reviewVersions'].values():
            key=revision['id']
            if revision['source']=='inherited':
                if verdicts[key]!=revision['initialStatus']:
                    raise ValueError('inherited Owner decision cannot be overwritten by this round')
            else:
                new.append(verdicts[key])
        reviewed=len(new)-new.count('PENDING')
        result['round2']=dict(newActions=len(new),reviewed=reviewed,accepted=new.count('ACCEPT'),
                              rate=new.count('ACCEPT')/reviewed if reviewed else None)
    return result


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('portfolio',type=Path)
    parser.add_argument('workbook',type=Path)
    parser.add_argument('output',type=Path)
    args=parser.parse_args()
    os.umask(0o077)
    if args.output.resolve().parent != args.portfolio.resolve().parent:
        raise ValueError('store new verdicts alongside the private portfolio')
    result=read_owner_workbook(json.loads(args.portfolio.read_text()),args.workbook)
    with args.output.open('x') as stream:
        json.dump(result,stream,ensure_ascii=False,indent=2)
    print(json.dumps(result['accuracy']['groups']))


if __name__=='__main__':
    main()
