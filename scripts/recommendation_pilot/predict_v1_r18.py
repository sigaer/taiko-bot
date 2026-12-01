"""Isolated offline V1 replay at fixed 20 IPS; never imported by the live bot.

Core algorithms and historical artifacts remain unchanged. The legacy Core
ceiling field name contains 35ips; the isolated scoring policy here is 20 IPS.
"""
import argparse
from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import time
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT));sys.dont_write_bytecode=True


@contextmanager
def offline_roll_policy():
    from sakura_taiko_core.recommendation import estimator as core
    from taiko_bot.recommendation_pilot.scoring_r18 import ROLL_SPEED_IPS
    old_cap,old_roll=core.ROLL_SPEED_CAP,core._roll_speed_from_chart_evidence
    core.ROLL_SPEED_CAP=float(ROLL_SPEED_IPS)
    core._roll_speed_from_chart_evidence=lambda *args,**kwargs:float(ROLL_SPEED_IPS)
    try:yield
    finally:core.ROLL_SPEED_CAP,core._roll_speed_from_chart_evidence=old_cap,old_roll


def main():
    parser=argparse.ArgumentParser()
    for key in ('pb-report','center','output'):parser.add_argument('--'+key,type=Path,required=True)
    args=parser.parse_args();out=args.output.resolve()
    if out.is_relative_to(ROOT) or out.is_relative_to(args.center.resolve()):raise ValueError('private external output required')
    os.umask(0o077);out.mkdir(mode=0o700,parents=True,exist_ok=False)
    from scripts.recommendation_pilot.evaluate_r172 import install_readonly_guard,file_hash
    install_readonly_guard(out)
    from scripts.recommendation_pilot.real_owner_review import bootstrap,digest
    bootstrap(args.pb_report.parent/'inputs',out)
    from scripts.recommendation_pilot.evaluate_r16 import capture_frozen
    from scripts.recommendation_pilot.evidence_r17 import _cutoff
    from taiko_store.publication import PublicationStore
    from taiko_bot.runtime.player.center.recommendation_support import score_calculator as calc,score_estimator as estimator
    from taiko_bot.recommendation_pilot.pb_prediction_r173 import CorePBSession
    from taiko_bot.recommendation_pilot.scoring_r18 import ROLL_SPEED_IPS,score_ceiling
    from sakura_taiko_core.recommendation import estimator as core
    prior_hash=file_hash(args.pb_report);previous=json.loads(args.pb_report.read_text())
    source=previous['source'];meta=source['player'];store=PublicationStore(args.center/'userdata',meta['playerId'])
    current,_=capture_frozen(store,meta)
    assert digest(current)==source['currentFingerprint']
    rows=previous['fullCandidates'];scope=next(r['prediction']['evidence']['scope'] for r in rows if r['prediction'].get('status')=='available')
    now=datetime.now(timezone.utc);cutoff=_cutoff(meta);predictions={};parity=[];started=time.monotonic()
    parity_ids={'song:1096:course:5','song:1304:course:4'} | {r['canonicalChartId'] for r in rows[:2]}
    with offline_roll_policy():
        session=CorePBSession(current['songs'],calculator=calc,estimator=estimator)
        assert all(s.roll_speed_ips is None or s.roll_speed_ips<=20 for s in session.base.samples)
        counts=dict(playerScoreRecords=len(current['songs']),historyCharts=len(session.base.samples),
            historyIdentities=len({s.identity for s in session.base.samples}),candidateCharts=len(rows))
        print(json.dumps(dict(stage='v1-inputs',**counts)),flush=True)
        for index,row in enumerate(rows,1):
            try:p=session.predict(row,scope=scope,feature_cutoff=cutoff,as_of=now)
            except (ValueError,KeyError,TypeError,ArithmeticError) as error:
                p=dict(status='unavailable',reasonCodes=['core_error:'+type(error).__name__],evidence=None)
            p.update(rollSpeedIPS=ROLL_SPEED_IPS,referenceRollSpeedIPS=ROLL_SPEED_IPS,
                scoreCeilingMeaning='Core modeled ceiling at fixed 20 roll hits/sec; not an absolute physical maximum')
            if p.get('evidence'):
                p['evidence']['prediction']['rollSpeedIPS']=ROLL_SPEED_IPS
                p['provenance']['rollSpeedIPS']=ROLL_SPEED_IPS
            predictions[row['canonicalChartId']]=p
            if p.get('status')=='available':
                metadata=session.base.chart_by_key[(row['song_id'],row['level'])]
                assert p['scoreCeiling']==score_ceiling(metadata)
                assert 0<p['stableScoreEstimate']<=p['predictedPB']<=p['scoreCeiling']
            if row['canonicalChartId'] in parity_ids and row['level'] in (4,5):
                original=estimator.build_score_estimator_profile(current['songs'],exclude_song_id=row['song_id'],exclude_level=row['level'])
                cached,_=session.profile_for(row['song_id'],row['level'])
                expected=core._estimate_with_profile(original,row['song_id'],row['level'],today=now.date())
                actual=core._estimate_with_profile(cached,row['song_id'],row['level'],today=now.date())
                assert asdict(expected)==asdict(actual)
                for snapshot in (actual.stable,actual.pb):
                    if snapshot:assert snapshot.roll_speed_ips==ROLL_SPEED_IPS
                parity.append(dict(canonicalChartId=row['canonicalChartId'],hostParity=True,fixedRollSpeedIPS=20))
            if index%50==0:print(json.dumps(dict(stage='v1-predicted',done=index,total=len(rows),seconds=round(time.monotonic()-started,1))),flush=True)
    assert core.ROLL_SPEED_CAP==35
    after,_=capture_frozen(store,meta);assert digest(after)==digest(current)
    assert file_hash(args.pb_report)==prior_hash
    report=dict(schema='bot-r1.8-v1-replay/1',rollSpeedIPS=ROLL_SPEED_IPS,
        inputRevision=digest(dict(player=meta['scoreSha256'],public=source['publicInputs'],cohort=source['localSnapshotRevision'])),
        source=dict(pbReportSha256=prior_hash,currentFingerprint=source['currentFingerprint'],
            implementationSha256=file_hash(Path(__file__)),coreSha256=file_hash(Path(core.__file__))),
        generatedAt=now.isoformat(),counts=counts,hostParity=parity,predictions=predictions)
    (out/'predictions.json').write_text(json.dumps(report,ensure_ascii=False,separators=(',',':'),allow_nan=False)+'\n')
    print(json.dumps(dict(stage='v1-complete',available=sum(p['status']=='available' for p in predictions.values()),**counts)),flush=True)


if __name__=='__main__':main()
