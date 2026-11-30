"""Private local-userdata Cohort replay. No production default imports this CLI.

Read current accounts, rerate with official Core, and compare Agent-only versus
local-first on identical current owner/catalog/personal evidence and policies.
"""
import argparse
from collections import Counter
from copy import deepcopy
from datetime import datetime, timezone
import gc
from hashlib import sha256
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from scripts.recommendation_pilot.real_owner_review import bootstrap, MODE_NAMES
from scripts.recommendation_pilot.evaluate_r17 import baseline_models, write_json_private
from scripts.recommendation_pilot.evaluate_r12 import write_private

FOCUS = ('song:1304:course:4', 'song:765:course:5', 'song:1450:course:5',
         'song:1419:course:5', 'song:463:course:4')


def install_readonly_guard(output):
    """Allow authorized userdata reads, but all writes only to private output."""
    output = output.resolve()
    def guard(event, args):
        if event in ('socket.connect', 'socket.getaddrinfo', 'subprocess.Popen', 'sqlite3.connect', 'os.system'):
            raise PermissionError('DB/network/process forbidden in local Cohort replay')
        paths = []
        if event == 'open' and isinstance(args[0], (str, bytes)):
            if args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND):
                paths = args[:1]
        elif event in ('os.mkdir', 'os.remove', 'os.rmdir', 'os.chmod', 'os.rename'):
            paths = args[:2] if event == 'os.rename' else args[:1]
        for path in paths:
            if isinstance(path, (str, bytes)) and not Path(os.fsdecode(path)).resolve().is_relative_to(output):
                raise PermissionError('Write outside private replay directory forbidden')
    sys.addaudithook(guard)


def file_hash(path):
    value = sha256()
    with path.open('rb') as source:
        for chunk in iter(lambda: source.read(1024*1024), b''):
            value.update(chunk)
    return value.hexdigest()


def slim_historical(path):
    # Discard old full-pool and per-player evidence before building local index.
    with path.open() as stream:
        prior = json.load(stream)
    result = dict(source=prior['source'],
        rawM0={m:r['rawModels']['M0'] for m,r in prior['runs'].items()},
        charts=sorted({f"song:{r['song_id']}:course:{r['level']}"
            for run in prior['runs'].values() for rows in run['models'].values() for r in rows}),
        models={m:{model:[dict(song_id=r['song_id'], level=r['level'], target_score=r.get('target_score'))
            for r in rows] for model,rows in run['models'].items()}
            for m,run in prior['runs'].items()},
        missing=sorted({f"song:{r['song_id']}:course:{r['level']}"
            for run in prior['runs'].values() for rows in run['models'].values() for r in rows
            if prior['chartQueries'].get(f"song:{r['song_id']}:course:{r['level']}", {}).get('status') != 'available'}))
    del prior
    gc.collect()
    return result


def main():
    parser = argparse.ArgumentParser()
    for name in ('center', 'prior-report', 'r15-report', 'r13-bundle', 'authority', 'artifact', 'output'):
        parser.add_argument('--'+name, required=True, type=Path)
    parser.add_argument('--player-id', required=True)
    args = parser.parse_args()
    center, out = args.center.resolve(), args.output.resolve()
    root = Path(__file__).resolve().parents[2]
    if out.is_relative_to(center) or out.is_relative_to(root) or not args.player_id.isdecimal():
        raise ValueError('Numeric authorized owner and output outside business/source trees required')
    out.mkdir(parents=True, mode=0o700, exist_ok=False)
    os.umask(0o077)
    install_readonly_guard(out)
    from scripts.recommendation_pilot.inputs_r171 import pin_inputs, verify_sources, rebuild_private_scoreline
    resources = out/'inputs'; manifest = pin_inputs(center, resources)
    bootstrap(resources, out)
    from scripts.recommendation_pilot.local_userdata_r172 import discover_userdata, iter_snapshots, read_selected
    from scripts.recommendation_pilot.population_r172 import build_population, anonymous_aggregate
    from scripts.recommendation_pilot.player_intelligence_r17 import compute_intelligence
    from scripts.recommendation_pilot.catalog_scope_r171 import scope_catalog
    from scripts.recommendation_pilot.evidence_r17 import build_evidence
    from scripts.recommendation_pilot.render_r172 import render_documents
    from taiko_bot.recommendation_pilot.local_cohort_r172 import LocalCohortIndex
    from taiko_bot.recommendation_pilot.local_evidence_r172 import local_evidence, select_evidence
    from taiko_bot.recommendation_pilot.cohort_models_r14 import canonical
    from taiko_bot.recommendation_pilot.cohort_models_r16 import run_models_r16
    from taiko_bot.recommendation_pilot.refinement_r171 import refine_delivery
    from taiko_bot.recommendation_pilot.candidate_pool_r15 import build_pools
    from taiko_bot.recommendation_pilot.cohort import catalog_revision
    from taiko_bot.recommendation_pilot.agent_intake_r15 import load_agent_package_r15
    from taiko_bot.recommendation_pilot.cohort_query_r15 import logical_mapping, rating_query, evaluate_native
    from taiko_bot.recommendation_pilot.actionability import compose_priority
    from taiko_bot.recommendation_pilot.target_context_r16 import assess_target
    from taiko_bot.runtime.player.center.recommendation_support import score_calculator as calc, target_recommend as targets, score_line, score_estimator

    progress = lambda item: print(json.dumps(item, ensure_ascii=False), flush=True)
    prior = slim_historical(args.prior_report)
    old_mapping = json.loads(args.r15_report.read_text())['mapping']
    authority = json.loads(args.authority.read_text())
    bundle = json.loads(args.r13_bundle.read_text())
    catalog = json.loads((resources/'songs/song_data.json').read_text())
    authority, bundle, refresh = scope_catalog(authority, catalog, bundle)
    private_cache = rebuild_private_scoreline(score_line, manifest)
    selection = discover_userdata(center/'userdata')
    descriptor = selection.account(args.player_id)
    if descriptor is None:
        raise ValueError('Owner latest effective snapshot unavailable')
    current, meta = read_selected(descriptor)
    if descriptor.kind != 'publication':
        raise ValueError('This acceptance owner must have a current Publication')
    now = datetime.now(timezone.utc)
    config = calc.load_rating_config(targets.RATING_PATH)
    table = calc.build_const_table(config['const_table']['const_to_score'])
    defaults, groups = calc.identity_inputs()
    population, owner, population_counts = build_population(selection, iter_snapshots=iter_snapshots,
        index_class=LocalCohortIndex, calculator=calc, config=config, const_table=table,
        default_ids=defaults, duplicate_groups=groups, owner_id=args.player_id, progress=progress)
    latest = compute_intelligence(current, meta, calculator=calc, rating_path=targets.RATING_PATH, as_of=now)
    if abs(latest['rating'] - owner['rating']) > 1e-9:
        raise ValueError('Owner formal Rating differs after account-chart deduplication')
    revision = catalog_revision({n:resources/'songs'/n for n in
        ('song_data.json', 'rating_structured_with_ids.json', 'taiko_goku_onis.json', 'song_data_raw.json')
        if (resources/'songs'/n).exists()})
    baseline = baseline_models(current, MODE_NAMES, calculator=calc, targets=targets)
    same_input = meta['scoreSha256'] == prior['source']['player']['scoreSha256']
    same_catalog = revision == prior['source']['catalogRevision']
    if same_input and same_catalog:
        assert baseline == prior['rawM0'], 'Frozen M0 differs on identical inputs'
    pools = build_pools(current, MODE_NAMES, calculator=calc, targets=targets)
    artifact_bytes = args.artifact.read_bytes()
    artifact_sha = sha256(artifact_bytes).hexdigest()
    intake = load_agent_package_r15(artifact_bytes)
    del artifact_bytes
    mapping = logical_mapping(intake.snapshot, authority, r14_mapping=old_mapping)
    rating = rating_query(latest['rating'], intake.snapshot)
    agent = {e['canonicalChartId']:evaluate_native(intake.snapshot, e, rating,
        semantics=intake.semantics, as_of=now) for e in mapping['charts'].values()}
    charts = set(population.chart_ids) | set(agent) | set(FOCUS) | set(prior['missing'])
    charts.update(canonical(r) for rows in pools.values() for r in rows)
    snapshot = sha256((''.join(sorted(d.score_sha256 for d in selection.descriptors))+
                       json.dumps(manifest, sort_keys=True)).encode()).hexdigest()
    queries, local, local_evidence_map = {}, {}, {}
    for chart in sorted(charts):
        pb = latest['scoreIndex'].get(chart, {}).get('pb')
        aggregate = population.query(chart, owner_id=args.player_id, rating_center=latest['rating'], pb=pb,
            owner_rating_excluding_chart=owner['ratingExcludingChart'].get(chart, owner['rating']))
        local[chart] = aggregate
        song, course = chart.split(':')[1::2]
        ev = local_evidence(aggregate, authority['charts'].get(f'{song}:{course}', {}),
            catalog_revision=authority['catalogRevision'], provenance=dict(
                sourceRevision='bot-r1.7.2-local-current/1', snapshotRevision=snapshot,
                asOf=now.isoformat(), timestampSemantics=selection.summary['timeSemantics'],
                observationWindow=selection.summary['sourceMtimeRangeUnixSeconds'],
                ratingConfigSha256=manifest['rating_structured_with_ids.json']['sha256'],
                duplicatePolicy='one verified account current snapshot; one unambiguous canonical chart PB'))
        local_evidence_map[chart] = ev
        queries[chart] = select_evidence(ev, agent.get(chart))
    progress(dict(stage='local-distributions', charts=len(local), accounts=population.summary()['accountCount']))
    provisional = {mode:run_models_r16(rows, candidate_pool=pools[mode], evidence_by_chart=queries,
        as_of=now)['models']['M1'] for mode,rows in baseline.items() if mode in ('goku', 'jinya')}
    fresh = build_evidence(current, meta, authority=authority, catalog_revision=authority['catalogRevision'],
        r13_bundle=bundle, mapping=mapping, baselines=baseline, pools=pools, calculator=calc,
        estimator=score_estimator, rating_path=targets.RATING_PATH, as_of=now, prediction_candidates=provisional)
    runs, positions, participation = {}, {}, {m:set() for m in ('M1','M2','M3')}
    for mode, rows in baseline.items():
        entry = fresh['modes'][mode]
        results = {}
        for source, evidence in (('agentOnly', agent), ('localPreferred', queries)):
            raw = run_models_r16(rows, candidate_pool=pools[mode], r13_rows=entry['r13Rows'],
                evidence_by_chart=evidence, technical_by_chart=entry['technicalByChart'],
                personal_by_chart=entry['personalByChart'], metadata_by_chart=entry['metadataByChart'], as_of=now)
            actions = []
            for row in rows:
                personal = entry['personalByChart'].get(canonical(row))
                context = assess_target(row, evidence.get(canonical(row)), personal, as_of=now)
                if context.get('personalEvidenceStatus') == 'available':
                    actions.append(dict(deepcopy(row), action=personal['action'],
                        actionability=context['originalActionability'], familyId=personal.get('familyId')))
            raw['audit']['M0'] = dict(priority=compose_priority(actions, limit=20))
            result = refine_delivery(raw, authority=authority, personal_by_chart=entry['personalByChart'],
                metadata_by_chart=entry['metadataByChart'])
            originals = {canonical(r):r for r in [*pools[mode], *rows]}
            for model, selected in result['models'].items():
                assert len(selected) <= 20
                assert len({canonical(r) for r in selected}) == len(selected)
                for row in selected:
                    assert row.get('target_score') == originals[canonical(row)].get('target_score')
                    row['reviewDetails'] = dict(technical=entry['technicalByChart'].get(canonical(row)),
                        personal=entry['personalByChart'].get(canonical(row)))
                priority = result['audit'][model]['priority']
                assert sum(r.get('actionability', {}).get('readiness') == 'ready_now' for r in priority)*2 >= len(priority)
                if source == 'localPreferred' and model in participation:
                    participation[model].update(result['audit'][model]['participatingCharts'])
            results[source] = result
        assert results['agentOnly']['models']['M0'] == results['localPreferred']['models']['M0']
        runs[mode] = results
        for row in pools[mode]:
            chart = canonical(row)
            positions.setdefault(chart, {})[mode] = population.query(chart,
                owner_id=args.player_id, rating_center=latest['rating'],
                pb=latest['scoreIndex'].get(chart, {}).get('pb'), target=row.get('target_score'))
        progress(dict(stage='compared-mode', mode=mode))
    # Only aggregated data and authorized owner results cross the process boundary.
    _, final_meta = read_selected(descriptor)
    assert final_meta['scoreSha256'] == meta['scoreSha256']
    verify_sources(center, manifest)
    assert file_hash(args.artifact) == artifact_sha
    recovered = [c for c in prior['missing'] if local_evidence_map.get(c, {}).get('allowedUses', {}).get('ranking')]
    candidate_charts = set(positions)
    missing_candidates = {c for c in candidate_charts if agent.get(c, {}).get('status') != 'available'}
    titles = {str(r['id']):r.get('song_name') for r in catalog}
    report = dict(schema='bot-r1.7.2-local-cohort-comparison/1', generatedAt=now.isoformat(),
        source=dict(player=meta, publicInputManifest=manifest, privateScoreline=private_cache,
            catalogRevision=revision, catalogRefresh=refresh, artifactSha256=artifact_sha,
            agentContentSha256=intake.snapshot.sha256,
            localSnapshotRevision=snapshot, sameOwnerInputAsR171=same_input, sameCatalogAsR171=same_catalog,
            allModelsShareCurrentOwnerAndPersonalEvidence=True),
        coverage=dict(reader=selection.summary, population=population_counts, index=population.summary(),
            localChartDistributions=sum(v['overall']['status']=='available' for v in local.values()),
            localConditionedDistributions=sum(v['conditioned']['status']=='available' for v in local.values()),
            localRankingEligible=sum(v.get('allowedUses', {}).get('ranking',False) for v in local_evidence_map.values()),
            selectedSources=dict(Counter(v.get('sourceSelection', {}).get('selectedSource', 'unknown') for v in queries.values())),
            historicalMissing=len(prior['missing']), recoveredMissing=len(recovered),
            currentCandidateCharts=len(candidate_charts), candidateAgentMissing=len(missing_candidates),
            candidateMissingRecovered=sum(local_evidence_map[c]['allowedUses']['ranking'] for c in missing_candidates),
            actualParticipatingCharts={m:len(ids) for m,ids in participation.items()},
            actualLocalParticipatingCharts={m:sum(queries[c].get('sourceSelection',{}).get('selectedSource')=='local-userdata' for c in ids)
                for m,ids in participation.items()}),
        latestIntelligence=latest, sourceTimeSemantics='Current snapshot observation/filesystem times, not play times; collection is per-account and not globally atomic.',
        localCharts=local, agentCharts=agent, selectedEvidence=queries, targetPositions=positions,
        runs=runs, historicalR171Models=prior['models'], historicalMissingCharts=prior['missing'],
        recoveredMissingCharts=recovered, focusCharts=list(FOCUS), titles=titles, authority=authority['charts'],
        evidenceDiagnostics=fresh['diagnostics'],
        validation=dict(codeValidation='Code Validation Passed', realRecommendationReview='Pending', ownerDecision=None,
            equalInputM0Verified=True, immutableOriginalTargets=True, priorityRatioVerified=True,
            ownerSnapshotUnchanged=True, publicInputsUnchanged=True),
        limitations=['Local accounts are not the full game population; latest saved PBs are not play sessions.',
            'Official primary Rating may include the queried chart. Leave-chart-out Core sensitivity is reported separately, not a replacement Rating.',
            'Local empirical inverse-CDF quantiles and Agent exported quantiles are separate methods/sources and not pooled.',
            'All source confidence intervals and absolute freshness guarantees remain unknown.',
            'Small local samples remain descriptive; Agent fallback is explicit and never adds peer counts.',
            'Ordinary score distributions alone do not grant Ready-Now, crown completion, personal prediction or training value.',
            'Agent-only control and local-preferred replay use identical fresh personal/technical evidence. Historic R171 differs in capture time and is labelled separately.',
            'Original 25 Owner labels are historical development data, not new validation or requested reviews.',
            'No production defaults, userdata, DB, Viewer, Agent export or official Rating formula were changed.'])
    write_json_private(out/'comparison.json', report)
    write_json_private(out/'local-cohort.json', dict(schema=report['schema'], snapshotRevision=snapshot,
        sourceRevision='bot-r1.7.2-local-current/1', asOf=now.isoformat(),
        ratingConfigSha256=manifest['rating_structured_with_ids.json']['sha256'],
        sourceTimeSemantics=report['sourceTimeSemantics'],
        coverage=report['coverage'], charts=anonymous_aggregate(local)))
    write_private(out/'latest-player-intelligence.json', latest)
    write_private(out/'coverage.json', report['coverage'])
    for name, body in render_documents(report).items():
        write_private(out/name, body)
    progress(dict(stage='complete', coverage=report['coverage']))


if __name__ == '__main__':
    main()
