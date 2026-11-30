"""Render existing computed results with exact catalog labels; never rerun a model."""
import argparse
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT),str(Path(__file__).resolve().parent)]
from evaluate_r17 import write_json_private
from evaluate_r12 import write_private
from review_material_r17 import prepare_material
from render_r17 import render_documents
from player_intelligence_r17 import render_score_updates
from comparison_r17 import render_before_after,render_prediction_changes


def main():
    p=argparse.ArgumentParser()
    for name in ('input','output','catalog','authority'):
        p.add_argument('--'+name,type=Path,required=True)
    args=p.parse_args(); out=args.output.resolve()
    if out.is_relative_to(ROOT) or out.is_relative_to(args.catalog.resolve().parent.parent):
        raise ValueError('Private material outside source/business trees required')
    out.mkdir(mode=0o700,parents=True,exist_ok=False)
    report=json.loads(args.input.read_text())
    prepare_material(report,json.loads(args.catalog.read_text()),json.loads(args.authority.read_text()))
    write_json_private(out/'comparison.json',report)
    write_private(out/'latest-player-intelligence.json',report['latestIntelligence'])
    write_private(out/'score-update-diff.md',render_score_updates(report['lineage'],report['snapshots'],report['scoreUpdates'])
                  +'\n'+render_prediction_changes(report['predictionChanges']))
    write_private(out/'before-after.md',render_before_after(report['beforeAfter'])+'\n'+render_prediction_changes(report['predictionChanges']))
    for name,content in render_documents(report).items(): write_private(out/name,content)
    write_private(out/'aggregate.json',dict(coverage=report['coverage'],snapshotCount=len(report['snapshots']),
        scoreUpdates=report['lineage']['scoreUpdateCount'],detailedCaseCount=len(report['detailedCases']),status=report['status']))
    write_private(out/'limitations.md',(args.input.parent/'limitations.md').read_text()+
        '\n- 当前 FC 原输出含一张国行目录未提供的难度，所有模型按原结果保留并显式标注，不进入 A/B/C/D；这是待处理的原入口问题。\n')
    print(json.dumps(dict(status='material-refreshed-without-model-recomputation',cases=len(report['detailedCases']))))


if __name__=='__main__': main()
