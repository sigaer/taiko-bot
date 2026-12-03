"""Bounded R1.9 nested family replay of the pinned owner Publication."""
import argparse
from collections import Counter
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT)); sys.dont_write_bytecode = True


def review_case_ids(path):
    """Read the small uniquely named historicalCases field without loading 436 MB.

    Frozen R1.7.1 schema has exactly one field with this name; outcomes are not read.
    Bound both the rolling search buffer and extracted identity array to 1 MiB.
    """
    marker = re.compile(r'"historicalCases"\s*:\s*')
    buffer = ''; found = False
    with path.open(encoding='utf-8') as stream:
        while True:
            chunk = stream.read(65536)
            if not chunk: raise ValueError('historical review identities missing or invalid')
            buffer += chunk
            if not found:
                match = marker.search(buffer)
                if not match:
                    buffer = buffer[-128:]; continue
                buffer = buffer[match.end():]; found = True
            try:
                value, _ = json.JSONDecoder().raw_decode(buffer)
                if not isinstance(value, list): raise ValueError('invalid review identities')
                return value
            except json.JSONDecodeError:
                if len(buffer) > 1024*1024: raise ValueError('review identity field too large')


def main():
    parser = argparse.ArgumentParser()
    for name in ('pb-report', 'cohort-report', 'historical', 'review-history', 'duplicate-audit', 'center', 'v2-dataset', 'output'):
        parser.add_argument('--'+name, required=True, type=Path)
    args = parser.parse_args(); out = args.output.resolve()
    if out.is_relative_to(ROOT) or out.is_relative_to(args.center.resolve()):
        raise ValueError('external private output required')
    os.umask(0o077); out.mkdir(mode=0o700, parents=True, exist_ok=False)
    from scripts.recommendation_pilot.evaluate_r172 import install_readonly_guard, file_hash
    install_readonly_guard(out)
    from scripts.recommendation_pilot.real_owner_review import bootstrap, digest
    resources = args.pb_report.parent/'inputs'; bootstrap(resources, out)
    from scripts.recommendation_pilot.evaluate_r16 import capture_frozen
    from scripts.recommendation_pilot.evidence_r17 import _cutoff
    from scripts.recommendation_pilot.predict_v1_r18 import offline_roll_policy
    from taiko_store.publication import PublicationStore
    from taiko_bot.runtime.player.center.recommendation_support import score_calculator as calc, score_estimator as est
    from taiko_bot.recommendation_pilot.prediction_r19 import GroupedCoreSession, GroupedV2Session
    from taiko_bot.recommendation_pilot.intelligence_r19 import partition, fold, bucket, context_for, allowed_family
    from taiko_bot.recommendation_pilot.scoring_r18 import score_ceiling
    from sakura_taiko_core.parser.v2_dataset import parse_v2_dataset_csv
    paths = (args.pb_report, args.cohort_report, args.historical, args.review_history, args.duplicate_audit, args.v2_dataset)
    hashes = {str(p): file_hash(p) for p in paths}
    previous = json.loads(args.pb_report.read_text()); historical = json.loads(args.historical.read_text())
    source = previous['source']; meta = source['player']
    assert source['priorReportSha256'] == hashes[str(args.cohort_report)]
    assert historical['source']['pbReportSha256'] == hashes[str(args.pb_report)]
    store = PublicationStore(args.center/'userdata', meta['playerId'])
    current, _ = capture_frozen(store, meta)
    assert digest(current) == source['currentFingerprint']
    rows = previous['fullCandidates']; now = datetime.now(timezone.utc); cutoff = _cutoff(meta)
    scope = next(r['prediction']['evidence']['scope'] for r in rows if r['prediction'].get('status') == 'available')
    input_revision = digest(dict(player=meta['scoreSha256'], public=source['publicInputs'], cohort=source['localSnapshotRevision']))
    dataset = parse_v2_dataset_csv(args.v2_dataset.read_text(encoding='utf-8-sig'), loaded_at_monotonic=0)
    resolve = est._chart_resolver(resources/'songs/taiko_goku_onis.json', resources/'songs/song_data.json')
    metadata = {(r['song_id'], r['level']): resolve(r['song_id'], r['level'], r['title']) for r in rows}
    ceilings = {k: score_ceiling(v) for k, v in metadata.items() if v}
    public = json.loads((resources/'songs/rating_structured_with_ids.json').read_text())
    features = {(int(r['id']), int(r['level'])): r for r in public['songs'].values() if r.get('id') and r.get('level')}
    all_predictions = {}; contexts = {}; samples = {}
    with offline_roll_policy():
        v1 = GroupedCoreSession(current['songs'], calculator=calc, estimator=est)
        from taiko_bot.recommendation_pilot.chart_identity_r19 import merge_family_ids
        duplicate_audit=json.loads(args.duplicate_audit.read_text())
        assert duplicate_audit['source']['currentFingerprint']==source['currentFingerprint']
        v1.family_ids=merge_family_ids(v1.base.default_ids,duplicate_audit['duplicateGroups'])
        defaults = v1.family_ids
        # Exclude every historically presented review song from independent tests.
        # Historical 25 labels are never read, trained on, or counted as validation.
        reviewed = {v1.family(int(c.split(':')[1])) for c in historical.get('ownerReview', {})}
        historical_cases = review_case_ids(args.review_history)
        reviewed.update(v1.family(int(c['canonicalChartId'].split(':')[1]))
                        for c in historical_cases if c.get('canonicalChartId'))
        review_songs = set()
        for r in previous['fullCandidates']:
            if r.get('ownerReview') or r.get('ownerDecision'):
                review_songs.add(r['song_id'])
        # Also collect previously selected M0–M3 songs: conservative review exclusion.
        for collection in previous['models'].values():
            review_songs.update(r['song_id'] for r in collection)
        # Pinned earlier real-review bundle identities, if available, are handled
        # through explicit caller history and never interpreted as outcome labels.
        reviewed.update(v1.family(s) for s in review_songs)
        v2 = GroupedV2Session(rows, dataset=dataset, metadata=metadata, ceilings=ceilings,
                             default_ids=defaults, input_revision=input_revision)
        families = {v1.family(s.song_id) for s in v1.base.samples} | {v1.family(r['song_id']) for r in rows}
        def sample(row, p):
            f = features.get((row['song_id'], row['level']), {})
            bpm = [float(v) for v in re.findall(r'\d+(?:\.\d+)?', str(f.get('bpm', '')))]
            from taiko_bot.recommendation_pilot.six_dimension import chart_feature
            from sakura_taiko_core.recommendation.target_score import required_dims_for_target_accuracy
            chart_demand = chart_feature(f)
            demand = required_dims_for_target_accuracy(feature=chart_demand,target_accuracy=.98,
                const_table=v1.base.const_table) if chart_demand else {}
            controls = dict(ceiling=p.get('scoreCeiling'), density=f.get('平均密度'), bpm=max(bpm) if bpm else None,
                difficulty=f.get('score'), big_song=demand.get('big_song', f.get('平均')),
                stamina=demand.get('stamina', f.get('体力')), speed=demand.get('speed', f.get('高速处理')),
                accuracy_power=demand.get('accuracy_power', f.get('score')),
                rhythm=demand.get('rhythm', f.get('节奏处理')), complex=demand.get('complex', f.get('复合处理')))
            # Use identical public controls across models, never player-derived demands.
            controls.update({k:(demand or {}).get(k) for k in ('big_song','stamina','speed','accuracy_power','rhythm','complex')})
            ceiling = p.get('scoreCeiling'); predicted = p.get('predictedPB')
            valid = p.get('status') == 'available' and type(ceiling) is int and type(predicted) is int and 0 < row['currentPB'] <= ceiling
            return dict(canonicalChartId=row['canonicalChartId'], familyId=v1.family(row['song_id']),
                actualPB=row['currentPB'], predictedPB=predicted, scoreCeiling=ceiling,
                normalizedResidual=(row['currentPB']-predicted)/ceiling if valid else None,
                residual=row['currentPB']-predicted if valid else None, valid=valid,
                course=row['level'], star=row['star'], features=controls,
                neighborCount=p.get('pbNeighborCount'), split=partition(v1.family(row['song_id']), reviewed))
        def predict_rows(selected, allowed, label, collect):
            v1.restrict(allowed); v2.restrict(allowed)
            for index, row in enumerate(selected, 1):
                chart = row['canonicalChartId']; outputs = {}
                for model, session in (('V1', v1), ('V2', v2)):
                    try:
                        p = session.predict(row if model == 'V1' else chart, scope=scope, feature_cutoff=cutoff, as_of=now)
                    except (ValueError, KeyError, TypeError, ArithmeticError) as error:
                        p = dict(status='unavailable', reasonCodes=[type(error).__name__+':'+str(error)], evidence=None)
                    p['familyId'] = v1.family(row['song_id']); p['trainingContext'] = label
                    assert p['familyId'] not in {n['familyId'] for n in p.get('neighborEvidence', [])}
                    assert all(n['familyId'] in allowed for n in p.get('neighborEvidence', []))
                    outputs[model] = p
                    collect[model].append(sample(row, p))
                if not label.startswith('inner:'):
                    all_predictions[chart] = outputs
                if index % 200 == 0:
                    print(json.dumps(dict(stage=label, done=index, total=len(selected))), flush=True)
            print(json.dumps(dict(stage=label, complete=len(selected))), flush=True)
        for context in ('train-0', 'train-1', 'train-2', 'evaluation'):
            allowed = {f for f in families if allowed_family(f, context, reviewed)}
            fitting = {f for f in allowed if bucket(f,'r19-calibration-role',5)<3}
            contexts[context] = dict(trainingFamilies=sorted(fitting),residualFamilies=sorted(allowed))
            calibration = {'V1': [], 'V2': []}
            for inner in range(3):
                training = {f for f in fitting if bucket(f, 'r19-inner-residual', 3) != inner}
                selected = [r for r in rows if v1.family(r['song_id']) in fitting
                            and bucket(v1.family(r['song_id']), 'r19-inner-residual', 3) == inner]
                predict_rows(selected, training, f'inner:{context}:{inner}', calibration)
            validation_rows = [r for r in rows if v1.family(r['song_id']) in allowed-fitting]
            predict_rows(validation_rows,fitting,f'inner:{context}:select-audit',calibration)
            contexts[context]['residualSamples'] = calibration
            target_rows = [r for r in rows if context_for(v1.family(r['song_id']), reviewed) == context]
            sample_out = {'V1': [], 'V2': []}
            predict_rows(target_rows, fitting, context, sample_out)
            for model in ('V1', 'V2'):
                samples.setdefault(model, []).extend(sample_out[model])
        assert len(all_predictions) == len(rows)
        # Mutation oracle: target PB is descriptive only for both models.
        oracle = []
        for chart in ('song:1096:course:5', 'song:954:course:5', 'song:993:course:5'):
            row = next(r for r in rows if r['canonicalChartId'] == chart)
            context = context_for(v1.family(row['song_id']), reviewed); allowed = set(contexts[context]['trainingFamilies'])
            v1.restrict(allowed); v2.restrict(allowed)
            before = v1.predict(row, scope=scope, feature_cutoff=cutoff, as_of=now)
            key = row['song_id'], row['level']; original_best = v1.base.best_map.get(key)
            v1.base.best_map[key] = dict(original_best or {}, high_score=1)
            changed = v1.predict(dict(row, currentPB=1), scope=scope, feature_cutoff=cutoff, as_of=now)
            if original_best is None: del v1.base.best_map[key]
            else: v1.base.best_map[key] = original_best
            assert [before.get(k) for k in ('stableScoreEstimate', 'predictedPB')] == [changed.get(k) for k in ('stableScoreEstimate', 'predictedPB')]
            before2 = v2.predict(chart, scope=scope, feature_cutoff=cutoff, as_of=now)
            old = v2.items[chart]['pb']; v2.items[chart]['pb'] = 1
            changed2 = v2.predict(chart, scope=scope, feature_cutoff=cutoff, as_of=now); v2.items[chart]['pb'] = old
            assert before2.get('predictedPB') == changed2.get('predictedPB')
            oracle.append(dict(canonicalChartId=chart, targetPBMutationInvariant=True))
    after, _ = capture_frozen(store, meta); assert digest(after) == digest(current)
    assert all(file_hash(Path(p)) == h for p, h in hashes.items())
    report = dict(schema='bot-r1.9-predictions/1', generatedAt=now.isoformat(), inputRevision=input_revision,
        source=dict(hashes=hashes, currentFingerprint=source['currentFingerprint'], baseline='8180b20b15395356a46a1d071cae33b2b5c40f74',
            implementationHashes={str(p.relative_to(ROOT)):file_hash(p) for p in (
                Path(__file__),ROOT/'taiko_bot/recommendation_pilot/prediction_r19.py',
                ROOT/'taiko_bot/recommendation_pilot/intelligence_r19.py',ROOT/'taiko_bot/recommendation_pilot/chart_identity_r19.py',
                ROOT/'packages/sakura-taiko-core/core/recommendation/estimator.py')}),
        protocol=dict(rollSpeedIPS=20, split='family hash: train 60%, validation 20%, final holdout 20%; reviewed families train only',
            targetTraining='train targets exclude outer train fold; validation and holdout use train only',
            residualTraining='assign fit/select/audit families BEFORE base prediction; fit-only three-fold OOF residuals; select/audit/outer targets predict from fit families only; no refit',
            parameterSelection='only inner residual samples; external validation and final holdout never tune rules',
            reviewedFamilies=sorted(reviewed), historicalReviewCases=len(historical_cases), attemptsCalibration=False,
            duplicateGroups=duplicate_audit['duplicateGroups'],familyGrouping='transitive Core aliases plus exact extracted timeline duplicates'),
        counts=dict(candidateCharts=len(rows), playerRecords=len(current['songs']),
            split=dict(Counter(s['split'] for s in samples['V1']))),
        predictions=all_predictions, samples=samples, contexts=contexts, mutationOracle=oracle,
        ceilings={r['canonicalChartId']: ceilings.get((r['song_id'], r['level'])) for r in rows})
    (out/'predictions.json').write_text(json.dumps(report, ensure_ascii=False, separators=(',', ':'), allow_nan=False)+'\n')
    print(json.dumps(dict(stage='complete', counts=report['counts'])), flush=True)


if __name__ == '__main__':
    main()
