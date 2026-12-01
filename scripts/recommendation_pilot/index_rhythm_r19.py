"""Index exact successful hit timelines from already extracted candidate files."""
import argparse
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[2]));sys.dont_write_bytecode=True


def main():
    parser=argparse.ArgumentParser()
    for key in ('report','output'):parser.add_argument('--'+key,type=Path,required=True)
    args=parser.parse_args()
    from scripts.recommendation_pilot.evaluate_r172 import file_hash,install_readonly_guard
    install_readonly_guard(args.output.parent)
    report=json.loads(args.report.read_text());groups={};count=0
    sequences=args.report.parent/'rhythm-sequences.jsonl.gz'
    with gzip.open(sequences,'rt',encoding='utf-8') as stream:
        for line in stream:
            result=json.loads(line)
            if not result.get('eligibleForProfile'):continue
            signature=[[e[k] for k in ('note','beat','bpm','seconds','delayEpoch','longEpoch')] for e in result['events']]
            key=sha256(json.dumps(signature,separators=(',',':')).encode()).hexdigest()
            groups.setdefault(key,[]).append(result['canonicalChartId']);count+=1
    result=dict(schema='bot-r1.9-chart-identity/1',candidateCount=report['coverage']['rhythm']['attempted'],
        successfulCharts=count,duplicateGroups=[v for v in groups.values() if len(v)>1],
        source=dict(reportSha256=file_hash(args.report),sequencesSha256=file_hash(sequences),
                    currentFingerprint=report['source']['currentFingerprint']),
        interpretation='identical successful note/color/beat/BPM/delay/long-note-epoch timelines; conservative union across song families')
    args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(dict(successfulCharts=count,duplicateGroups=result['duplicateGroups'])))


if __name__=='__main__':main()
