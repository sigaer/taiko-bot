"""Two-round final real acceptance: fresh official input, frozen models, delivery fix.

Run only under memory QA. All derived personal output stays outside source and
business trees. No deployment, DB, network, new TJA extraction or Owner relabel.
"""
import argparse
from copy import deepcopy
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from real_owner_review import bootstrap, capture, MODE_NAMES
from evaluate_r12 import write_private
from evaluate_r17 import baseline_models, install_guard, write_json_private
from snapshot_r17 import capture_lineage
from player_intelligence_r17 import compute_intelligence


def main():
    parser = argparse.ArgumentParser()
    for name in ('center', 'prior-report', 'r15-report', 'r13-bundle', 'authority', 'artifact', 'output'):
        parser.add_argument('--'+name, type=Path, required=True)
    parser.add_argument('--player-id', required=True)
    parser.add_argument('--validation-record', required=True)
    parser.add_argument('--focus-chart', action='append', required=True)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    center, out = args.center.resolve(), args.output.resolve()
    if out.is_relative_to(root) or out.is_relative_to(center):
        raise ValueError('Private output must be outside source/business trees')
    out.mkdir(parents=True, exist_ok=True, mode=0o700); out.chmod(0o700)
    from inputs_r171 import pin_inputs, verify_sources, rebuild_private_scoreline
    resource_root = out.parent / (out.name+"-inputs")
    input_manifest = pin_inputs(center, resource_root)
    bootstrap(resource_root, out)
    install_guard(center, args.player_id)
    from taiko_store.publication import PublicationStore
    from taiko_bot.recommendation_pilot.actionability import compose_priority
    from taiko_bot.recommendation_pilot.cohort import catalog_revision
    from taiko_bot.recommendation_pilot.review_adapter_r12 import digest
    from taiko_bot.recommendation_pilot.cohort_models_r14 import canonical
    from taiko_bot.recommendation_pilot.cohort_models_r16 import run_models_r16
    from taiko_bot.recommendation_pilot.target_context_r16 import assess_target
    from taiko_bot.recommendation_pilot.refinement_r171 import refine_delivery
    from taiko_bot.recommendation_pilot.candidate_pool_r15 import build_pools
    from taiko_bot.recommendation_pilot.agent_intake_r15 import load_agent_package_r15
    from taiko_bot.recommendation_pilot.cohort_query_r15 import logical_mapping, rating_query, evaluate_native
    from taiko_bot.runtime.player.center.recommendation_support import score_calculator as calc, target_recommend as targets, score_estimator, score_line
    from evidence_r17 import build_evidence, _chart_features
    from comparison_r17 import _compare_rows
    from render_r171 import render_documents
    from validate_r171 import validate_report
    from catalog_scope_r171 import scope_catalog

    private_scoreline = rebuild_private_scoreline(score_line, input_manifest)
    prior = json.loads(args.prior_report.read_text())
    # Drop old full pools and old player evidence immediately. Only immutable
    # outputs and source references are retained for historical comparison.
    prior = dict(source=prior['source'], lineage=prior['lineage'],
        anchor=prior['snapshots'][0]['meta'], historicalCases=prior['historicalCases'],
        models={m:r['models'] for m,r in prior['runs'].items()})
    mapping15 = json.loads(args.r15_report.read_text())['mapping']
    chart_bundle = json.loads(args.r13_bundle.read_text())
    authority = json.loads(args.authority.read_text())
    store = PublicationStore(center/'userdata', args.player_id)
    lineage = capture_lineage(store, prior['anchor'])
    current, meta = lineage['snapshots'][-1]['current'], lineage['snapshots'][-1]['meta']
    now = datetime.now(timezone.utc)
    paths = {n:resource_root/'songs'/n for n in ('song_data.json', 'rating_structured_with_ids.json', 'taiko_goku_onis.json')}
    if (resource_root/'songs/song_data_raw.json').exists():
        paths['song_data_raw.json'] = resource_root/'songs/song_data_raw.json'
    revision = catalog_revision(paths)
    catalog = json.loads(paths['song_data.json'].read_text())
    authority, chart_bundle, catalog_refresh = scope_catalog(authority, catalog, chart_bundle)
    latest = compute_intelligence(current, meta, calculator=calc, rating_path=targets.RATING_PATH, as_of=now)
    baselines = baseline_models(current, MODE_NAMES, calculator=calc, targets=targets)
    same_catalog = revision == prior['source']['catalogRevision']
    if same_catalog and meta['scoreSha256'] == prior['source']['player']['scoreSha256']:
        for mode, rows in baselines.items():
            if digest(rows) != digest(prior['models'][mode]['M0']):
                raise ValueError('Same-input M0 differs from frozen R1.7: '+mode)
    intake = load_agent_package_r15(args.artifact.read_bytes())
    mapping = logical_mapping(intake.snapshot, authority, r14_mapping=mapping15)
    rating = rating_query(latest['rating'], intake.snapshot)
    queries = {entry['canonicalChartId']:evaluate_native(intake.snapshot, entry, rating,
        semantics=intake.semantics, as_of=now) for entry in mapping['charts'].values()}
    pools = build_pools(current, MODE_NAMES, calculator=calc, targets=targets)
    provisional = {mode:run_models_r16(rows, candidate_pool=pools[mode], evidence_by_chart=queries,
        as_of=now)['models']['M1'] for mode,rows in baselines.items() if mode in ('goku','jinya')}
    fresh = build_evidence(current, meta, authority=authority, catalog_revision=authority['catalogRevision'],
        r13_bundle=chart_bundle, mapping=mapping, baselines=baselines, pools=pools, calculator=calc,
        estimator=score_estimator, rating_path=targets.RATING_PATH, as_of=now, prediction_candidates=provisional)
    print(json.dumps(dict(stage='fresh-current-evidence', scoreUpdates=lineage['chain']['scoreUpdateCount'],
        predictions=fresh['diagnostics']['personalPredictionsGenerated'])), flush=True)
    structures, _ = _chart_features(chart_bundle)
    names = {song['id']:song.get('song_name') for song in catalog}
    runs, details, changes = {}, {}, {}
    for mode, rows in baselines.items():
        entry = fresh['modes'][mode]
        raw = run_models_r16(rows, candidate_pool=pools[mode], r13_rows=entry['r13Rows'],
            evidence_by_chart=queries, technical_by_chart=entry['technicalByChart'],
            personal_by_chart=entry['personalByChart'], metadata_by_chart=entry['metadataByChart'], as_of=now)
        original_actions = []
        for row in rows:
            chart = canonical(row); personal = entry['personalByChart'].get(chart)
            context = assess_target(row, queries.get(chart), personal, as_of=now)
            if context.get('personalEvidenceStatus') == 'available':
                original_actions.append(dict(deepcopy(row), action=personal['action'],
                    actionability=context['originalActionability'], familyId=personal.get('familyId')))
        raw['audit']['M0'] = dict(priority=compose_priority(original_actions, limit=20))
        delivery = refine_delivery(raw, authority=authority, personal_by_chart=entry['personalByChart'],
            metadata_by_chart=entry['metadataByChart'])
        raw['evaluatedModels']['M0'] = pools[mode]
        runs[mode] = dict(version=delivery['version'], models=delivery['models'], audit=delivery['audit'],
            beforeModels=raw['models'], rawModels={'M0':deepcopy(rows)},
            evaluatedModels=raw['evaluatedModels'], beforeAudit=raw['audit'],
            historicalR17Models=prior['models'][mode])
        changes[mode] = {model:_compare_rows(raw['models'][model], delivery['models'][model], latest, latest)
            for model in ('M0','M1','M2','M3')}
        details[mode] = {}
        unique = {canonical(row):row for row in pools[mode]}
        unique.update({canonical(row):row for row in rows})
        for chart, row in unique.items():
            official = authority['charts'].get(f"{row['song_id']}:{row['level']}", {})
            policy = official.get('policies', {}).get('cn_current_playable', {})
            active = official.get('chartId') == chart and policy.get('eligible') is True
            score = latest['scoreIndex'].get(chart, {})
            personal = entry['personalByChart'].get(chart)
            context = assess_target(row, queries.get(chart), personal, as_of=now)
            classes = {m:dict(group='D' if active else None, readiness='not_actionable',
                reason='可用谱面的自由探索；具体目标/训练收益未获专用证据支持',
                contractRef='B4 priority-actionability-contract.md: Discovery') for m in ('M0','M1','M2','M3')}
            if context.get('personalEvidenceStatus') == 'available' and context['originalActionability']['readiness'] in ('ready_now','reasonable_stretch'):
                classes = {m:dict(group='B', readiness=context['originalActionability']['readiness'],
                    reason='原冲分动作有独立个人证据；是否进入A由最终组合决定',
                    contractRef='B4 priority-actionability-contract.md: Worth Improving') for m in classes}
            details[mode][chart] = dict(title=row.get('title') or score.get('title') or names.get(row['song_id']),
                star=official.get('officialStar'), availability='active' if active else 'unavailable',
                availabilityEvidence=policy, currentPB=score.get('pb'), crown=score.get('crown'),
                sixDimensionMatch=entry['technicalByChart'].get(chart, {}).get('sixDimensionMatch'),
                technical=entry['technicalByChart'].get(chart), technicalStructure=structures.get(chart),
                personalPrediction=personal, cohort=queries.get(chart),
                modelContextByModel={m:context for m in classes}, classificationByModel=classes)
    latest['predictionCoverage'] = fresh['diagnostics']
    same_input = meta['scoreSha256'] == prior['source']['player']['scoreSha256']
    report = dict(schema='bot-r1.7.1-private-acceptance/1', generatedAt=now.isoformat(),
        status=dict(codeValidation='Code Validation Passed', validationRecord=args.validation_record,
            ownerReview='Real Recommendation Review Pending', ownerDecision=None),
        source=dict(player=meta, catalogRevision=revision, authorityRevision=authority['catalogRevision'],
            artifactSha256=sha256(args.artifact.read_bytes()).hexdigest(),
            historicalR17Sha256=file_hash(args.prior_report), sameScoreInputAsR17=same_input,
            sameCatalogInputAsR17=same_catalog, catalogRefresh=catalog_refresh,
            publicInputManifest=input_manifest, privateScoreline=private_scoreline,
            modelVersion='frozen-R1.6-plus-explicit-current-CN-delivery',
            currentFingerprint=digest(current)),
        lineage=lineage['chain'], includedPublications=[s['meta']['publication'] for s in lineage['snapshots']],
        latestIntelligence=latest, ratingQuery=rating, chartQueries=queries, runs=runs, rowDetails=details,
        beforeAfter=changes, historicalCases=prior['historicalCases'], focusCharts=args.focus_chart,
        evidenceDiagnostics=fresh['diagnostics'],
        limitations=[
            'No ranking thresholds, personal score estimates, six-dimensional normalization or B4 rules were tuned to five charts.',
            'M0 raw output is frozen. Final M0 delivery is its current-CN-eligible subset without refill; experimental models filter full pools before existing composition.',
            'Only known catalog-unavailable difficulty removal and explanation precision were refined. This is not evidence of generalized recommendation improvement.',
            'Small-step flags compare the original PB gap with one quarter of Core stable-score improvement; they are experimental, not a fact that the original milestone is too low.',
            'Core stable/PB estimates are not per-play predictions or guarantees. Source PB quantiles are not personal success probabilities.',
            'Training stimulus and personal technical prerequisites remain unknown without dedicated evidence; chart structure alone does not establish training benefit.',
            'Existing frozen R1.3 chart features are reused only where local resource metadata remains unchanged; no full catalog parsing or new Cohort export occurred.',
            'Official availability uses the recorded authority capture, checked against current local membership/difficulty metadata. It is not a fresh cabinet observation.',
            'Crown recommendations retain dedicated goal semantics; score distributions do not establish FC/DF readiness.',
            'The original25 Owner labels remain historical development data and are neither relabelled nor reissued.',
            'Owner decision remains pending. No production default, player data or database was changed.'])
    _, after_meta = capture(store)
    if after_meta['publication'] != meta['publication'] or after_meta['scoreSha256'] != meta['scoreSha256']:
        raise ValueError('Current Publication changed during evaluation; results not published')
    verify_sources(center, input_manifest)
    if catalog_revision(paths) != revision or file_hash(args.artifact) != report['source']['artifactSha256']:
        raise ValueError('Shared catalog/Cohort changed during evaluation')
    report['source']['currentVerifiedAt'] = datetime.now(timezone.utc).isoformat()
    report['validation'] = validate_report(report)
    report['coverage'] = aggregate(report)
    write_private(out/'latest-player-intelligence.json', latest)
    write_json_private(out/'comparison.json', report)
    for name, body in render_documents(report).items():
        write_private(out/name, body)
    write_private(out/'limitations.md', '# R1.7.1 限制\n\n'+'\n'.join('- '+s for s in report['limitations'])+'\n')
    write_private(out/'aggregate.json', report['coverage'])
    print(json.dumps(dict(stage='complete', **report['coverage']), ensure_ascii=False), flush=True)


def file_hash(path):
    h = sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda:stream.read(1024*1024), b''):
            h.update(chunk)
    return h.hexdigest()


def aggregate(report):
    from taiko_bot.recommendation_pilot.cohort_models_r14 import canonical
    output = dict(modeCount=len(report['runs']), inputCharts=len(report['chartQueries']),
        scoreUpdates=report['lineage']['scoreUpdateCount'],
        personalPredictions=report['evidenceDiagnostics']['personalPredictionsGenerated'],
        focusCount=len(report['focusCharts']), models={})
    for model in ('M0','M1','M2','M3'):
        runs = list(report['runs'].values())
        rows = [row for run in runs for row in run['models'][model]]
        audits = [run['audit'][model] for run in runs]
        differences = [change[model] for change in report['beforeAfter'].values()]
        output['models'][model] = dict(displayedRows=len(rows), distinctCharts=len({canonical(r) for r in rows}),
            removed=sum(len(d['removed']) for d in differences), added=sum(len(d['added']) for d in differences),
            moved=sum(len(d['moved']) for d in differences), originalTargetsChanged=sum(len(d['targetChanged']) for d in differences),
            dailySuggestions=sum(len(a['selectedCalibrationActions']) for a in audits),
            priorityActions=sum(len(a['priority']) for a in audits),
            readyNow=sum(r['actionability']['readiness']=='ready_now' for a in audits for r in a['priority']))
    return output


if __name__ == '__main__':
    main()
