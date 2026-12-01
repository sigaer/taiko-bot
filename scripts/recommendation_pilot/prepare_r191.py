"""Materialize frozen R1.9 evidence without rerunning predictors or scanning TJA."""
import argparse
from collections import defaultdict
import gc
import gzip
import json
import os
from pathlib import Path
from statistics import median
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT)); sys.dont_write_bytecode = True


def main():
    parser = argparse.ArgumentParser()
    for name in ('r19-report', 'predictions', 'feedback', 'sequences', 'output'):
        parser.add_argument('--'+name, type=Path, required=True)
    args = parser.parse_args(); out = args.output.resolve(); os.umask(0o077)
    if any(out.is_relative_to(p) for p in (ROOT, Path('/home/sigaer/taiko'))):
        raise ValueError('external private output required')
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    from scripts.recommendation_pilot.evaluate_r172 import install_readonly_guard, file_hash
    install_readonly_guard(out)
    from taiko_bot.recommendation_pilot.intelligence_r19 import GENERAL_FEATURES, scales, quantile, context_for
    from taiko_bot.recommendation_pilot.residual_r19 import correction
    from taiko_bot.recommendation_pilot.evidence_r191 import structure_limits
    paths = (args.r19_report, args.predictions, args.feedback, args.sequences)
    hashes = {str(p): file_hash(p) for p in paths}
    old = json.loads(args.r19_report.read_text())
    assert old['validation']['codeValidation'] == 'Code Validation Passed'
    for path, value in old['source']['implementationHashes'].items():
        assert file_hash(ROOT/path) == value
    assert old['source']['hashes'][str(args.predictions)] == hashes[str(args.predictions)]
    data = {k: old[k] for k in ('predictions', 'quality', 'personalRhythm', 'rhythm', 'calibration', 'protocol', 'coverage')}
    columns = ('canonicalChartId', 'familyId', 'song_id', 'level', 'title', 'star', 'currentPB', 'scoreCeiling', 'viewerUrl', 'cohort')
    data['rows'] = [{k: r[k] for k in columns} for r in old['rows']]
    data['r19Decisions'] = {}
    for chart, variants in old['decisions'].items():
        d = variants['Full Model']
        data['r19Decisions'][chart] = {k: d[k] for k in ('confidence', 'agreement', 'cohort', 'targets', 'evidence')}
        data['r19Decisions'][chart].update(
            quality={n: {k: v for k, v in q.items() if k not in ('matches', 'sourceFamilies')} for n, q in d['quality'].items()},
            personalRhythm={'status': d['personalRhythm']['status']})
    data.update(r19Models=old['models']['Full Model'], r19Audit=old['audit']['Full Model'],
        r19Validation=old['validation'], asOf=old['generatedAt'], sourceHashes=hashes,
        r19ImplementationHashes=old['source']['implementationHashes'],
        feedback=json.loads(args.feedback.read_text()), baselineSHA='2515954bce5ccd2d1d694d7cc31b9c58386d6b07')
    del old, variants, d; gc.collect()
    print('Frozen R1.9 decisions compacted; original predictions unchanged.', flush=True)
    pred = json.loads(args.predictions.read_text())
    assert pred['protocol']['rollSpeedIPS'] == 20
    for path, value in pred['source']['implementationHashes'].items():
        assert file_hash(ROOT/path) == value
    ledger = {}
    for context, values in pred['contexts'].items():
        ledger[context] = {}
        for model in ('V1', 'V2'):
            description = data['calibration'][context][model]['calibration']
            fit_families = set(description['fittingFamilies'])
            audit_families = set(description['auditFamilies'])
            assert not fit_families & audit_families
            assert fit_families <= set(values['trainingFamilies'])
            samples = values['residualSamples'][model]
            fit = [r for r in samples if r['familyId'] in fit_families and r['valid']]
            audit = [r for r in samples if r['familyId'] in audit_families and r['valid']]
            scale = scales(fit, GENERAL_FEATURES)
            errors = {}
            for r in audit:
                bias = correction(r, fit, scale, description['selectedMode'])
                if bias is not None:
                    errors[r['canonicalChartId']] = dict(familyId=r['familyId'], adjustedResidual=r['normalizedResidual']-bias)
            ledger[context][model] = errors
    data['residualQuantiles'] = {}
    replayed = 0
    for row in data['rows']:
        chart = row['canonicalChartId']; context = context_for(row['familyId'], pred['protocol']['reviewedFamilies'])
        data['residualQuantiles'][chart] = {}
        for model, quality in data['quality'][chart].items():
            selected = [ledger[context][model][m['canonicalChartId']] for m in quality['matches']]
            families = [r['familyId'] for r in selected]
            assert row['familyId'] not in families and len(families) == len(set(families))
            errors = [r['adjustedResidual'] for r in selected]
            if quality.get('interval'):
                assert abs(median(map(abs, errors))-quality['medianAbsoluteNormalizedError']) < 1e-12
                assert abs(quantile(errors, .1)-quality['empiricalErrorQ10']) < 1e-12
                assert abs(quantile(errors, .9)-quality['empiricalErrorQ90']) < 1e-12
                replayed += 1
            data['residualQuantiles'][chart][model] = dict(familyCount=len(families), families=families,
                q25=quantile(errors, .25), q50=quantile(errors, .5), q75=quantile(errors, .75),
                source='same frozen audit families as R1.9 local error interval; no refit')
    data['maxBPM'] = {}
    with gzip.open(args.sequences, 'rt', encoding='utf-8') as stream:
        for line in stream:
            structure = json.loads(line)
            data['maxBPM'][structure['canonicalChartId']] = max((e['bpm'] for e in structure.get('events', [])), default=None)
    assert len(data['maxBPM']) == len(data['rows']) == 1439
    data['structureLimits'] = {}
    for context, values in pred['contexts'].items():
        permitted = set(values['trainingFamilies']); families = {}
        for row in sorted(data['rows'], key=lambda r: r['canonicalChartId']):
            chart = row['canonicalChartId']; structure = data['rhythm'][chart]
            if row['familyId'] in permitted and structure.get('eligibleForProfile'):
                families.setdefault(row['familyId'], dict(structure['features'], maxBPM=data['maxBPM'][chart]))
        data['structureLimits'][context] = structure_limits(list(families.values()))
    reviewed_charts = {r['canonicalChartId'] for r in data['feedback']['records']}
    data['newReviewFamilies'] = sorted({r['familyId'] for r in data['rows'] if r['canonicalChartId'] in reviewed_charts})
    data['preparationValidation'] = dict(frozenResidualIntervalsReplayed=replayed, baseModelsRerun=False,
        tjaReparsed=False, cohortRegenerated=False, originalOwnerFeedbackPreserved=True,
        reviewedFamiliesNotIndependentValidation=True)
    assert all(file_hash(Path(p)) == h for p, h in hashes.items())
    with (out/'inputs.json').open('w') as stream:
        json.dump(data, stream, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
    print(json.dumps(dict(validation=data['preparationValidation'], limits=data['structureLimits']), ensure_ascii=False))


if __name__ == '__main__':
    main()
