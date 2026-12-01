"""Nine-column final acceptance workbook, preserving previous owner comments."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT)); sys.dont_write_bytecode = True
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from scripts.recommendation_pilot.render_r191 import label, fmt, before_after, reason, focus_ids

HEADERS = ['PB推荐（歌曲 / 当前PB）', '稳定目标（R1.9 → R1.9.1）', 'PB挑战（R1.9 → R1.9.1）',
           'V1 / V2对照', 'Cohort位置', '节奏与个人证据', '可信等级（前 → 后）', '变更理由', 'Owner评价']


def export(report_path, output):
    os.umask(0o077)
    report = json.loads(report_path.read_text())
    rows = {r['canonicalChartId']: r for r in report['rows']}
    feedback = {r['canonicalChartId']: r['ownerComment'] for r in report['feedback']['records']}
    wb = Workbook(); wb.remove(wb.active)
    expected = []

    def sheet(name):
        ws = wb.create_sheet(name); ws.append(HEADERS)
        return ws

    def append(ws, values, url=None):
        ws.append(values)
        for cell in ws[ws.max_row]:
            if isinstance(cell.value, str):
                cell.data_type = 's'
        if url:
            ws.cell(ws.max_row, 1).hyperlink = url

    def entry(ws, chart, prefix=''):
        row = rows[chart]; d = report['decisions'][chart]; old = report['previousDecisions'][chart]
        p = report['predictionSnapshot'][chart]
        compare = (f"V1 稳定 {fmt(p['V1'].get('stableScoreEstimate'))} / PB {fmt(p['V1'].get('predictedPB'))}\n"
            f"V2 稳定不支持 / PB下四分位参考 {fmt(p['V2'].get('stablePBProxy'))} / PB {fmt(p['V2'].get('predictedPB'))}\n"
            '原始预测保持冻结；'+d['agreement']['state'])
        cohort = d['cohort']
        positions = ' / '.join(cohort['positions'][k] for k in ('PB', 'stable', 'challenge'))
        cohort_text = 'Q25 / Q50 / Q75：'+' / '.join(fmt(cohort[k]) for k in ('q25', 'q50', 'q75'))+'\nPB / 稳定 / 挑战：'+positions
        a = d['acceptance']; fit = report['rhythmEvidence'][chart]
        neutral = '同类残差未见稳定偏差；不等于已掌握技术' if fit['status'] == 'Normal Performance' else '专项结论：'+fit['status']
        rhythm = neutral+'\n'+('简单结构筛查通过' if a['simpleStructure']['eligible'] else '未使用简单结构挑战规则')
        if a['negativeStructureEvidence']:
            rhythm += '\n已有未解决的多歌曲族负残差'
        comment = 'R1.9：'+feedback.get(chart, '未审阅')+'\nR1.9.1：待最终验收（填写接受 / 拒绝及原因）'
        values = [prefix+label(row)+f"\n当前PB {fmt(row['currentPB'])}",
            *[before_after(old['targets'][k]['executableTarget'], d['targets'][k]['executableTarget']) for k in ('stable', 'pb_challenge')],
            compare, cohort_text, rhythm, old['confidence']+' → '+d['confidence'], reason(d), comment]
        append(ws, values, row['viewerUrl'])
        expected.append((ws.title, ws.max_row, values, row['viewerUrl']))

    ws = sheet('最终PB推荐')
    membership = {}
    for kind, selected in report['models'].items():
        for item in selected:
            membership.setdefault(item['canonicalChartId'], []).append(('稳定' if kind == 'stable' else '挑战')+' #'+str(item['rank']))
    for chart, ranks in membership.items():
        entry(ws, chart, prefix=' / '.join(ranks)+' · ')
    ws = sheet('重点与Owner反馈')
    for chart in focus_ids(report):
        entry(ws, chart)
    ws = sheet('原推荐验收追踪')
    for item in report['feedback']['records']:
        if item['sheet'] == '最终PB推荐':
            entry(ws, item['canonicalChartId'])
    ws = sheet('阅读说明')
    for text in (
        'Code Validation Passed；Prediction Validation Pending；Real Recommendation Review Pending；Owner Accepted / Rejected待填写。',
        '原Owner反馈完整保留；旧目标接受不自动等于新目标接受，数值是否合理由Owner最终决定。',
        'High表示可解释的个人预测证据，不是个人成功率；Normal Performance不是技术掌握证明。',
        'V2没有稳定估计。PB下四分位参考只作对照，不替代V1稳定证据。',
        'Q75是群体参照，不是个人上限。新挑战数值来自个人模型的既有残差，仍受原Core/B4约束。',
        '本轮保留20次/秒计分假设；交付后冻结R1.9，停止算法扩展。未部署或替换生产默认。'):
        append(ws, [None, None, None, None, None, None, None, text, None])
    for ws in wb:
        ws.freeze_panes = 'B2'; ws.auto_filter.ref = ws.dimensions; ws.sheet_view.showGridLines = False
        for cell in ws[1]:
            cell.font = Font(bold=True, color='FFFFFF'); cell.fill = PatternFill('solid', fgColor='245848')
        for i, width in enumerate((48, 28, 28, 60, 60, 50, 24, 95, 70), 1):
            ws.column_dimensions[get_column_letter(i)].width = width
        for row in ws:
            for cell in row:
                cell.alignment = Alignment(vertical='top', wrap_text=True)
        for i in range(2, ws.max_row+1):
            ws.row_dimensions[i].height = 112
    with output.open('xb') as stream:
        wb.save(stream)
    check = load_workbook(output)
    assert all(ws.max_column == 9 and [c.value for c in ws[1]] == HEADERS for ws in check)
    for name, i, values, url in expected:
        assert [c.value for c in check[name][i]] == values
        assert check[name].cell(i, 1).hyperlink.target == url
        assert 'R1.9.1：待最终验收' in check[name].cell(i, 9).value
    assert all(c.data_type != 'f' for ws in check for row in ws for c in row)
    result = dict(sheets={ws.title: ws.max_row-1 for ws in check}, columns=9,
        priorOwnerCommentsPreserved=True, newOwnerDecisionPending=True, scoreCellsVerified=True,
        noFormulas=True, sha256=sha256(output.read_bytes()).hexdigest())
    (output.parent/'excel-validation.json').write_text(json.dumps(result, ensure_ascii=False, indent=2)+'\n')
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    for key in ('report', 'output'):
        parser.add_argument('--'+key, type=Path, required=True)
    args = parser.parse_args(); print(json.dumps(export(args.report, args.output), ensure_ascii=False))
