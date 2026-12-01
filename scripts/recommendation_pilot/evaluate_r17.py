"""Private latest-Publication acceptance replay, without changing any model.

Only derived personal results are written, outside source and business trees.
Run through the existing memory QA wrapper with the explicitly authorized ID.
"""
import argparse
from collections import Counter
from copy import deepcopy
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from real_owner_review import bootstrap, capture, MODE_NAMES
from evaluate_r12 import write_private
from snapshot_r17 import capture_lineage, diff_scores
from player_intelligence_r17 import compute_intelligence, render_score_updates


def write_json_private(path, value):
    """Stream large derived comparisons without duplicating them in memory."""
    with os.fdopen(os.open(path, os.O_WRONLY|os.O_CREAT|os.O_EXCL, 0o600), 'w') as stream:
        encoder = json.JSONEncoder(ensure_ascii=False, allow_nan=False, indent=2)
        for chunk in encoder.iterencode(value):
            stream.write(chunk)
        stream.write('\n')


def baseline_models(current, modes, *, calculator, targets):
    """Call original generators at their ordinary quota; never slice a larger run."""
    records = current.get('songs', [])
    stats, songs, table = calculator.build_all_stats_from_records(records, json_path=targets.RATING_PATH)
    scores = {}
    for row in records:
        try:
            key = int(row['song_no']), int(row['level'])
            scores[key] = max(scores.get(key, 0), int(row['high_score']))
        except (KeyError, TypeError, ValueError):
            continue
    result = {}
    for mode in modes:
        if mode.startswith('six:'):
            rows = deepcopy(calculator.recommend_songs(stats, songs, table, best_key=mode[4:], limit=20))
            for row in rows:
                row['score'] = scores.get((row['song_id'], row['level']))
        else:
            rows = deepcopy(targets.compute_target_recommendations_from_userdata(current, mode).rows)
            for row in rows:
                row['target_key'] = mode
        result[mode] = rows
    return result


def install_guard(center, player_id):
    authorized = (center/'userdata'/player_id, center/'userdata/.taiko-publications'/player_id)
    def guard(event, values):
        if event in ('sqlite3.connect', 'socket.connect', 'socket.getaddrinfo', 'subprocess.Popen'):
            raise PermissionError('No DB/network/process in private acceptance replay')
        if event == 'open' and isinstance(values[0], (str, bytes)):
            path = Path(os.fsdecode(values[0])).resolve(); mode, flags = values[1:3]
            if path.is_relative_to(center/'userdata') and not any(path.is_relative_to(p) for p in authorized):
                raise PermissionError('Other player forbidden')
            if path.is_relative_to(center) and ((isinstance(mode, str) and any(c in mode for c in 'wax+'))
                    or flags & (os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC)):
                raise PermissionError('Business writes forbidden')
        if event in ('os.remove', 'os.rename', 'os.rmdir', 'os.mkdir'):
            for value in values[:2] if event == 'os.rename' else values[:1]:
                if isinstance(value, (str, bytes)) and Path(os.fsdecode(value)).resolve().is_relative_to(center):
                    raise PermissionError('Business filesystem mutations forbidden')
    sys.addaudithook(guard)


def main():
    parser = argparse.ArgumentParser()
    for name in ('center', 'r16-report', 'r15-report', 'r13-bundle', 'authority', 'artifact', 'output'):
        parser.add_argument('--'+name, type=Path, required=True)
    parser.add_argument('--player-id', required=True)
    parser.add_argument('--validation-record', required=True)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    center, out = args.center.resolve(), args.output.resolve()
    if out.is_relative_to(root) or out.is_relative_to(center):
        raise ValueError('Private output outside source/business trees required')
    out.mkdir(parents=True, exist_ok=True, mode=0o700); out.chmod(0o700)
    bootstrap(center, out)
    install_guard(center, args.player_id)
    from taiko_store.publication import PublicationStore
    from taiko_bot.recommendation_pilot.cohort import catalog_revision
    from taiko_bot.recommendation_pilot.review_adapter_r12 import digest
    from taiko_bot.recommendation_pilot.cohort_models_r14 import canonical
    from taiko_bot.recommendation_pilot.cohort_models_r16 import run_models_r16
    from taiko_bot.recommendation_pilot.target_context_r16 import assess_target
    from taiko_bot.recommendation_pilot.actionability import compose_priority
    from taiko_bot.recommendation_pilot.candidate_pool_r15 import build_pools
    from taiko_bot.recommendation_pilot.agent_intake_r15 import load_agent_package_r15
    from taiko_bot.recommendation_pilot.cohort_query_r15 import logical_mapping, rating_query, evaluate_native
    from taiko_bot.runtime.player.center.recommendation_support import score_calculator as calc, target_recommend as targets, score_estimator
    from evidence_r17 import build_evidence, _chart_features
    from comparison_r17 import compare_snapshots, render_before_after, compare_predictions, render_prediction_changes
    from render_r17 import render_documents, select_detailed_cases

    prior = json.loads(args.r16_report.read_text())
    # Keep only the frozen outputs needed for comparison; large historical
    # full-pool evidence is not current evidence and need not occupy memory.
    prior = dict(source=prior['source'], cases=prior['cases'], runs={mode:dict(
        models=run['models'], audit={model:{k:v for k,v in audit.items()
            if k in ('selectedCalibrationActions','priority')} for model,audit in run['audit'].items()})
        for mode,run in prior['runs'].items()})
    prior15 = json.loads(args.r15_report.read_text())['mapping']
    chart_bundle = json.loads(args.r13_bundle.read_text())
    authority = json.loads(args.authority.read_text())
    store = PublicationStore(center/'userdata', args.player_id)
    lineage = capture_lineage(store, prior['source']['player'])
    current, meta = lineage['snapshots'][-1]['current'], lineage['snapshots'][-1]['meta']
    now = datetime.now(timezone.utc)
    paths = {n:center/'songs'/n for n in ('song_data.json', 'rating_structured_with_ids.json', 'taiko_goku_onis.json')}
    if (center/'songs/song_data_raw.json').exists():
        paths['song_data_raw.json'] = center/'songs/song_data_raw.json'
    revision = catalog_revision(paths)
    if revision != chart_bundle['catalogRevision']:
        raise ValueError('Current catalog differs from frozen chart evidence; explicit refresh required')
    goals = []
    for run in prior['runs'].values():
        goals.extend(run['models']['M0'])
        for model in ('M2', 'M3'):
            goals.extend(run['audit'][model].get('selectedCalibrationActions', []))
    snapshots, baseline_runs = [], []
    for item in lineage['snapshots']:
        intelligence = compute_intelligence(item['current'], item['meta'], calculator=calc,
            rating_path=targets.RATING_PATH, as_of=now, goals=goals)
        snapshots.append(dict(meta=item['meta'], intelligence=intelligence))
        baseline_runs.append(baseline_models(item['current'], MODE_NAMES, calculator=calc, targets=targets))
    latest = snapshots[-1]['intelligence']; baseline = baseline_runs[-1]
    if lineage['chain']['status'] == 'anchored':
        for mode, rows in baseline_runs[0].items():
            if digest(rows) != digest(prior['runs'][mode]['models']['M0']):
                raise ValueError('Original M0 replay differs under current official inputs: '+mode)
    updates = []
    for index, (left, right) in enumerate(zip(lineage['snapshots'], lineage['snapshots'][1:])):
        a, b = snapshots[index]['intelligence'], snapshots[index+1]['intelligence']
        change = diff_scores(left['current'], right['current'], goals)
        changed = {c['canonicalChartId'] for c in change['changes']}
        change.update(fromPublication=left['meta']['publication'], toPublication=right['meta']['publication'],
            ratingDelta=b['rating']-a['rating'],
            sixDimensionDelta={k:b['sixDimensions'][k]-v for k,v in a['sixDimensions'].items()},
            newlyCompletedGoals=[g for g in change['completedGoals'] if g['status']=='newly_met_observed'],
            affectedCandidates=[dict(mode=mode, canonicalChartId=canonical(row))
                for mode, rows in baseline_runs[index].items() for row in rows if canonical(row) in changed])
        updates.append(change)
    print(json.dumps(dict(stage='captured-current', snapshots=len(snapshots), scoreUpdates=lineage['chain']['scoreUpdateCount'])), flush=True)

    intake = load_agent_package_r15(args.artifact.read_bytes()); native = intake.snapshot
    mapping = logical_mapping(native, authority, r14_mapping=prior15)
    rating = rating_query(latest['rating'], native)
    queries = {entry['canonicalChartId']:evaluate_native(native, entry, rating, semantics=intake.semantics, as_of=now)
        for entry in mapping['charts'].values()}
    pools = build_pools(current, MODE_NAMES, calculator=calc, targets=targets)
    provisional = {mode:run_models_r16(rows, candidate_pool=pools[mode], evidence_by_chart=queries,
        as_of=now)['models']['M1'] for mode, rows in baseline.items() if mode in ('goku', 'jinya')}
    fresh = build_evidence(current, meta, authority=authority, catalog_revision=authority['catalogRevision'],
        r13_bundle=chart_bundle, mapping=mapping, baselines=baseline, pools=pools, calculator=calc,
        estimator=score_estimator, rating_path=targets.RATING_PATH, as_of=now, prediction_candidates=provisional)
    print(json.dumps(dict(stage='fresh-evidence', personalPredictions=fresh['diagnostics']['personalPredictionsGenerated'])), flush=True)
    runs, row_details = {}, {}
    structures, _ = _chart_features(chart_bundle)
    for mode, rows in baseline.items():
        entry = fresh['modes'][mode]
        runs[mode] = run_models_r16(rows, candidate_pool=pools[mode], r13_rows=entry['r13Rows'],
            evidence_by_chart=queries, technical_by_chart=entry['technicalByChart'],
            personal_by_chart=entry['personalByChart'], metadata_by_chart=entry['metadataByChart'], as_of=now)
        runs[mode]['evaluatedModels']['M0'] = deepcopy(pools[mode])
        if digest(runs[mode]['models']['M0']) != digest(rows):
            raise ValueError('M0 changed')
        original_actions = []
        for row in rows:
            chart = canonical(row); personal = entry['personalByChart'].get(chart)
            context = assess_target(row, queries.get(chart), personal, as_of=now)
            if context.get('personalEvidenceStatus') == 'available':
                original_actions.append(dict(deepcopy(row), action=personal['action'],
                    actionability=context['originalActionability'], familyId=personal.get('familyId')))
        runs[mode]['audit']['M0'] = dict(priority=compose_priority(original_actions, limit=20),
            semantics='separate B4 annotation of unchanged M0 original actions; no ranking or target change')
        row_details[mode] = {}
        all_rows = {canonical(r):r for r in pools[mode]}; all_rows.update({canonical(r):r for r in rows})
        for chart, row in all_rows.items():
            official = authority['charts'].get(f"{row['song_id']}:{row['level']}", {})
            active = official.get('chartId') == chart and official.get('policies', {}).get('cn_current_playable', {}).get('eligible') is True
            score = latest['scoreIndex'].get(chart, {})
            technical = entry['technicalByChart'].get(chart, {})
            context = assess_target(row, queries.get(chart), entry['personalByChart'].get(chart), as_of=now)
            classes = {}
            for model in ('M0','M1','M2','M3'):
                # D is a fallback exploration interpretation, never a claim that
                # a missing personal target or unknown training benefit is ready.
                classes[model] = dict(group='D' if active else None,
                    readiness='not_actionable', reason='当前可用谱面的自由探索；具体目标/训练价值未获专用证据支持',
                    contractRef='B4 priority-actionability-contract.md: Discovery')
                if context.get('personalEvidenceStatus') == 'available':
                    evaluation = context['originalActionability']
                    if evaluation['readiness'] in ('ready_now','reasonable_stretch'):
                        classes[model] = dict(group='B', readiness=evaluation['readiness'],
                            reason='原冲分动作具有独立个人证据；是否进入A由最终组合决定',
                            contractRef='B4 priority-actionability-contract.md: Worth Improving')
            row_details[mode][chart] = dict(title=row.get('title') or score.get('title'),
                star=official.get('officialStar'), currentPB=score.get('pb'), crown=score.get('crown'),
                availability='active' if active else 'unknown', sixDimensionMatch=technical.get('sixDimensionMatch'),
                technical=technical, technicalStructure=structures.get(chart), cohort=queries.get(chart),
                modelContextByModel={m:context for m in ('M0','M1','M2','M3')},
                personalPrediction=entry['personalByChart'].get(chart), classificationByModel=classes)
        for model in ('M0','M1','M2','M3'):
            priority=runs[mode]['audit'][model]['priority']
            if priority and sum(r['actionability']['readiness']=='ready_now' for r in priority)*2<len(priority):
                raise ValueError('B4 A-group ratio failed')
    before = compare_snapshots(snapshots, baseline_runs, prior['runs'], runs)
    prediction_changes = compare_predictions(prior['runs'], {m:e['personalByChart'] for m,e in fresh['modes'].items()})
    coverage = dict(inputCharts=len(native.charts), availableDistributions=sum(q['status']=='available' for q in queries.values()),
        modeCount=len(runs), models={})
    for model in ('M0','M1','M2','M3'):
        audits=[run['audit'][model] for run in runs.values()]
        selected=[r for run in runs.values() for r in run['models'][model]]
        coverage['models'][model]=dict(displayedRows=len(selected), distinctDisplayedCharts=len({canonical(r) for r in selected}),
            priorityActions=sum(len(a['priority']) for a in audits), readyNow=sum(r['actionability']['readiness']=='ready_now' for a in audits for r in a['priority']),
            participatingCharts=len({c for a in audits for c in a.get('participatingCharts',[])}),
            displayedDailySuggestions=sum(bool(r.get('targetContextR16',{}).get('calibration')) for r in selected) if model in ('M2','M3') else 0)
    latest['predictionCoverage']=fresh['diagnostics']
    latest['candidateCoverage']={m:dict(fullPool=len(pools[m]), originalDisplayed=len(baseline[m]),
        personalContextCount=len(fresh['modes'][m]['personalByChart'])) for m in MODE_NAMES}
    report=dict(schema='bot-r1.7-private-acceptance/1', generatedAt=now.isoformat(),
        status=dict(codeValidation='Code Validation Passed', validationRecord=args.validation_record,
                    ownerReview='Real Recommendation Review Pending', ownerDecision=None),
        source=dict(player=meta, catalogRevision=revision, authorityRevision=authority['catalogRevision'],
            artifactSha256=sha256(args.artifact.read_bytes()).hexdigest(), historicalR16Sha256=sha256(args.r16_report.read_bytes()).hexdigest(),
            historicalReadMode='bounded immutable lineage to recorded R1.6 anchor', modelVersion='unchanged-R1.6-current-input-replay'),
        lineage=lineage['chain'], snapshots=snapshots, scoreUpdates=updates, latestIntelligence=latest,
        ratingQuery=rating, chartQueries=queries, runs=runs, rowDetails=row_details,
        beforeAfter=before, predictionChanges=prediction_changes, coverage=coverage, evidenceDiagnostics=fresh['diagnostics'],
        historicalCases=[{k:c[k] for k in ('canonicalChartId','caseId','exactReviewKey') if k in c} for c in prior['cases']],
        limitations=[
            'All models use one latest captured Publication. Historical R1.6 outputs are not current predictions.',
            'Only unchanged M0 recomputation across snapshots isolates score input effects. Full R1.6 comparison also refreshes player evidence and technical coverage.',
            'Original25 labels remain historical development evidence and are neither relabelled nor transferred to current actions.',
            'Chart structure is bounded existing R1.3 extraction; unknown technical prerequisites and training stimulus remain unknown.',
            'Cohort is the existing single-center observed PB distribution; no rematching, personal success probability or reverse Rating distribution is inferred.',
            'Personal Core estimates are bounded selected played score targets, independently exclude target identity, and do not prove success or training benefit.',
            'M0 display remains unchanged; full-pool original-generator rows are supplemental comparisons, not expanded M0 display. B4/group annotations are separate. FC/DF and training lack new specialized readiness evidence where explicitly unknown.',
            'Goal completion covers recorded R1.6 recommendation actions only, not an unread production goal database.',
            'Publication/source timestamps and counters are not play-session records. Owner has not yet accepted any model.'])
    from review_material_r17 import prepare_material
    prepare_material(report, json.loads(paths['song_data.json'].read_text()), authority)
    # Do not silently mix another live update into any derived output.
    _, latest_meta = capture(store)
    if latest_meta['publication']!=meta['publication'] or latest_meta['scoreSha256']!=meta['scoreSha256']:
        raise ValueError('Publication advanced during replay; rerun from the new current snapshot')
    report['source']['currentVerifiedAt']=datetime.now(timezone.utc).isoformat()
    write_private(out/'latest-player-intelligence.json',latest)
    write_json_private(out/'comparison.json',report)
    write_private(out/'score-update-diff.md',render_score_updates(lineage['chain'],snapshots,updates)+'\n'+render_prediction_changes(prediction_changes))
    write_private(out/'before-after.md',render_before_after(before)+'\n'+render_prediction_changes(prediction_changes))
    for name,content in render_documents(report).items():
        write_private(out/name,content)
    write_private(out/'limitations.md','# R1.7 验证与限制\n\n'+ '\n'.join('- '+v for v in report['limitations'])+'\n')
    write_private(out/'aggregate.json',dict(coverage=coverage, snapshotCount=len(snapshots),
        scoreUpdates=lineage['chain']['scoreUpdateCount'], detailedCaseCount=len(report['detailedCases']), status=report['status']))
    print(json.dumps(dict(stage='complete', **coverage, detailedCases=len(report['detailedCases'])),ensure_ascii=False))


if __name__ == '__main__':
    main()
