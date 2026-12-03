"""One bounded R1.9.1 decision replay on frozen evidence, with integrated checks."""
import argparse
from collections import Counter, defaultdict
from datetime import datetime
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT)); sys.dont_write_bytecode = True


def main():
    parser = argparse.ArgumentParser()
    for name in ('inputs', 'core-inputs', 'qa', 'output'):
        parser.add_argument('--'+name, type=Path, required=True)
    args = parser.parse_args(); out = args.output.resolve(); os.umask(0o077)
    if any(out.is_relative_to(p) for p in (ROOT, Path('/home/sigaer/taiko'))):
        raise ValueError('external private output required')
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    from scripts.recommendation_pilot.evaluate_r172 import install_readonly_guard, file_hash
    install_readonly_guard(out)
    from scripts.recommendation_pilot.real_owner_review import bootstrap, digest
    bootstrap(args.core_inputs, out)
    from taiko_bot.recommendation_pilot.intelligence_r19 import context_for
    from taiko_bot.recommendation_pilot.evidence_r191 import simple_structure, independent_support, replicated_neutral
    from taiko_bot.recommendation_pilot.target_acceptance_r191 import refine
    from taiko_bot.recommendation_pilot.ranking_r19 import rank
    from taiko_bot.recommendation_pilot.actionability import evaluate as b4
    from taiko_bot.recommendation_pilot.scoring_r18 import score_ceiling
    from taiko_bot.runtime.player.center.recommendation_support.score_estimator import _chart_resolver
    from sakura_taiko_core.recommendation.estimator import score_target_tolerance
    manifest = json.loads((args.qa/'manifest.json').read_text())
    assert manifest['exitCode'] == manifest['wrapperExitCode'] == 0
    assert file_hash(args.qa/'output.log') == manifest['log']['sha256']
    tests = next(json.loads(line) for line in (args.qa/'output.log').read_text().splitlines() if line.startswith('{"testsRun":'))
    assert tests['testsRun'] >= 40 and tests['failures'] == tests['errors'] == tests['guardViolations'] == 0
    data = json.loads(args.inputs.read_text())
    for path, value in data['sourceHashes'].items():
        assert file_hash(Path(path)) == value
    for path, value in data['r19ImplementationHashes'].items():
        assert file_hash(ROOT/path) == value
    immutable = {k: digest(data[k]) for k in ('predictions', 'quality', 'feedback', 'r19Decisions', 'r19Models')}
    feedback = defaultdict(list)
    for item in data['feedback']['records']:
        feedback[item['canonicalChartId']].append(item)
    as_of = datetime.fromisoformat(data['asOf'])
    decisions = {}
    for row in data['rows']:
        chart = row['canonicalChartId']
        context = context_for(row['familyId'], data['protocol']['reviewedFamilies'])
        structure = simple_structure(data['rhythm'][chart], data['maxBPM'][chart], data['structureLimits'][context])
        decisions[chart] = refine(row, data['r19Decisions'][chart], data['predictions'][chart],
            data['quality'][chart], data['personalRhythm'][chart], structure, data['residualQuantiles'][chart],
            as_of=as_of, owner_feedback=feedback[chart])
    assert len(decisions) == 1439
    by_chart = {r['canonicalChartId']: r for r in data['rows']}
    resources = args.core_inputs/'songs'
    resolve = _chart_resolver(resources/'taiko_goku_onis.json', resources/'song_data.json')
    actions = 0; changes = []; crossings = []; all_positions = []; retained_count = 0
    for chart, d in decisions.items():
        row = by_chart[chart]; old = data['r19Decisions'][chart]
        v2 = data['predictions'][chart]['V2']
        assert v2.get('stableScoreEstimate') is None
        if v2.get('evidence'):
            assert v2['evidence']['estimate']['stableScore'] is None
        if d['confidence'] == 'High':
            assert all(v['strong'] for v in independent_support(data['predictions'][chart], data['quality'][chart]).values())
            assert d['agreement']['state'] == 'Agreement' and not d['acceptance']['negativeStructureEvidence']
        stable, challenge = (d['targets'][k]['executableTarget'] for k in ('stable', 'pb_challenge'))
        if stable is not None and challenge is not None:
            assert stable < challenge
        metadata = resolve(row['song_id'], row['level'], row['title'])
        ceiling = score_ceiling(metadata) if metadata else None
        assert ceiling == row['scoreCeiling']
        for kind, target in d['targets'].items():
            old_score = old['targets'][kind]['executableTarget']; new_score = target['executableTarget']
            if old_score != new_score:
                changes.append(dict(canonicalChartId=chart, title=row['title'], kind=kind, before=old_score,
                    after=new_score, confidenceBefore=old['confidence'], confidenceAfter=d['confidence'],
                    acceptance=d['acceptance']['changes'], reasons=target['reasons']))
            if d['confidence'] in ('Low', 'Insufficient'):
                assert new_score is None and target['action'] is None
            if new_score is not None:
                assert row['currentPB'] < new_score <= ceiling
                tolerance = score_target_tolerance(metadata, new_score, 20)
                assert tolerance and tolerance['reachable']
                action = target['action']
                assert action['targetScore'] == action['action']['target_score'] == new_score
                assert b4(action['action'], data['predictions'][chart]['V1']['evidence'], as_of=as_of) == action['actionability']
                actions += 1
            actual_cross = d['cohort']['crossing']['stable' if kind == 'stable' else 'challenge']
            if actual_cross:
                assert d['confidence'] == 'High' and replicated_neutral(data['personalRhythm'][chart])
                crossings.append(dict(canonicalChartId=chart, kind=kind, target=new_score,
                    cohort=d['cohort'], independentSupport=d['evidence']['components']['IndependentModelSupport']))
            all_positions.append(dict(canonicalChartId=chart, kind=kind, currentPB=row['currentPB'], target=new_score,
                position=d['cohort']['positions']['stable' if kind == 'stable' else 'challenge'],
                PBPosition=d['cohort']['positions']['PB'], crossesQ25ToQ75=actual_cross,
                q25=d['cohort']['q25'], q50=d['cohort']['q50'], q75=d['cohort']['q75']))
        if d['acceptance']['ownerAcceptedTargetRetained']:
            assert all(d['targets'][k]['executableTarget'] == old['targets'][k]['executableTarget'] for k in ('stable', 'pb_challenge'))
            retained_count += 1
    assert all(digest(data[k]) == v for k, v in immutable.items())
    assert decisions['song:1096:course:5']['acceptance']['negativeStructureEvidence']
    assert all(t['executableTarget'] is None for t in decisions['song:1096:course:5']['targets'].values())
    assert all(t['executableTarget'] is None for t in decisions['song:993:course:5']['targets'].values())
    assert decisions['song:150:course:4']['targets']['pb_challenge']['executableTarget'] == data['r19Decisions']['song:150:course:4']['targets']['pb_challenge']['executableTarget']
    ranks = {kind: rank(data['rows'], {c: {'Full Model': d} for c, d in decisions.items()}, 'Full Model', kind)
             for kind in ('stable', 'pb_challenge')}
    for rows in ranks.values():
        assert len(rows) <= 20 and len({r['familyId'] for r in rows}) == len(rows)
        a = [r for r in rows if r['group'] == 'A']
        assert 2*sum(r['actionability']['readiness'] == 'ready_now' for r in a) >= len(a)
    status = dict(codeValidation='Code Validation Passed', predictionValidation='Prediction Validation Pending',
        realRecommendationReview='Real Recommendation Review Pending', ownerAcceptedRejected=None,
        previousOwnerReview='R1.9 partially accepted; original feedback preserved; no verdict for new scores inferred',
        reason='Final decision-policy acceptance replay, not a new independent predictive-quality experiment',
        frozenAfterDelivery=True, productionDefaultsChanged=False, deployed=False)
    validation = dict(targetedTests=tests, qaUnit=manifest['runId'], sourceHashesVerified=True,
        candidates=1439, executableActionsVerified=actions, core20IPSAndOriginalB4=True,
        immutableModelsAndFeedback=immutable, acceptedRecommendationsRetained=retained_count,
        allTargetCohortPositionsChecked=len(all_positions), executedCrossings=len(crossings),
        futureHoldoutExcludesReviewedFamilies=data['newReviewFamilies'], historicalHoldoutReusedAsNewValidation=False,
        preparation=data['preparationValidation'])
    report = dict(schema='bot-r1.9.1-final-acceptance/1', generatedAt=datetime.now().astimezone().isoformat(),
        frozenAsOf=data['asOf'], status=status, validation=validation,
        source=dict(input=str(args.inputs), inputSHA256=file_hash(args.inputs), hashes=data['sourceHashes'],
            baselineSHA=data['baselineSHA'], r19ImplementationSHA='1a68dbc762c3bcb70b924fb9ca3599ca75bb624a',
            implementationHashes={str(p.relative_to(ROOT)): file_hash(p) for p in
                [Path(__file__), *sorted((ROOT/'taiko_bot/recommendation_pilot').glob('*r191.py'))]}),
        rows=data['rows'], decisions=decisions, previousDecisions=data['r19Decisions'], models=ranks,
        previousModels=data['r19Models'], feedback=data['feedback'], changes=changes,
        coverage=data['coverage'], confidence=dict(Counter(d['confidence'] for d in decisions.values())),
        previousConfidence=data['r19Audit']['confidence'],
        actions={k: sum(d['targets'][k]['action'] is not None for d in decisions.values()) for k in ranks},
        cohortPositions=all_positions, executedCrossings=crossings,
        blockedCrossings=[dict(canonicalChartId=c, **a) for c, d in decisions.items() for a in d['acceptance']['cohortAudit'] if a['blocked']],
        structureLimits=data['structureLimits'], predictionSnapshot=data['predictions'],
        rhythmEvidence=data['personalRhythm'], simpleStructureEligible=sum(d['acceptance']['simpleStructure']['eligible'] for d in decisions.values()))
    for path, value in data['sourceHashes'].items():
        assert file_hash(Path(path)) == value
    with (out/'comparison.json').open('w') as stream:
        json.dump(report, stream, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
    (out/'validation.json').write_text(json.dumps(dict(status=status, **validation), ensure_ascii=False, indent=2)+'\n')
    from scripts.recommendation_pilot.render_r191 import write
    write(report, out)
    focus = [r['canonicalChartId'] for r in data['feedback']['records'] if r['sheet'] == '重点回归' or r['verdict'].startswith('slightly_low')]
    print(json.dumps(dict(status=status, validation={k: v for k,v in validation.items() if k not in ('immutableModelsAndFeedback', 'futureHoldoutExcludesReviewedFamilies')},
        confidence=report['confidence'], actions=report['actions'], changes=dict(Counter(c['kind'] for c in changes)),
        focus={c: dict(confidence=decisions[c]['confidence'], targets={k: t['executableTarget'] for k,t in decisions[c]['targets'].items()},
            simple=decisions[c]['acceptance']['simpleStructure'], challenge=decisions[c]['acceptance']['challengeEvidence']) for c in focus}), ensure_ascii=False))


if __name__ == '__main__':
    main()
