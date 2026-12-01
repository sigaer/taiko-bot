"""Current-snapshot evidence for the private R1.7 replay.

Only chart-bound extraction output survives an old replay. Player capacity,
training prerequisites, actions, Owner labels and prediction evidence do not.
No TJA files, private files, database or network are read by this adapter.
"""
from copy import deepcopy
from datetime import datetime, timezone

from taiko_bot.recommendation_pilot.actionability import evaluate, target_hash
from taiko_bot.recommendation_pilot.cohort_models_r14 import canonical
from taiko_bot.recommendation_pilot.cohort_models_r15 import _technical_veto
from taiko_bot.recommendation_pilot.personal_prediction_r16 import generate_context
from taiko_bot.recommendation_pilot.review_adapter_r12 import digest
from taiko_bot.recommendation_pilot.six_dimension import build_reference, chart_feature
from taiko_bot.recommendation_pilot.six_dimension_r13 import match_candidate
from taiko_bot.recommendation_pilot.technical_features_r13 import VERSION as EXTRACTOR_VERSION
from taiko_bot.recommendation_pilot.training_match_r13 import evaluate_training_match

VERSION = 'bot-r1.7-current-evidence/1'
MAX_PERSONAL_ESTIMATES = 80
CHART_FIELDS = ('canonicalChartId', 'chartRevision', 'sourceHash')


def _mapping(value):
    return value if isinstance(value, dict) else {}


def _chart_features(bundle):
    """Copy the extraction payload only, never its old player-scoped envelope."""
    output, conflicts = {}, set()
    for entries in _mapping(bundle.get('candidateContexts')).values():
        for context in _mapping(entries).values():
            features = _mapping(_mapping(context).get('technicalFeatures'))
            binding = _mapping(features.get('binding'))
            chart = binding.get('canonicalChartId')
            if (features.get('extractorVersion') != EXTRACTOR_VERSION
                    or features.get('status') != 'available'
                    or any(not isinstance(binding.get(k), str) or not binding[k] for k in CHART_FIELDS)):
                continue
            if chart in output and digest(output[chart]) != digest(features):
                conflicts.add(chart)
            else:
                output[chart] = deepcopy(features)
    for chart in conflicts:
        output.pop(chart, None)
    return output, sorted(conflicts)


def _unique_rows(*collections):
    output, seen = [], set()
    for rows in collections:
        for row in rows:
            chart = canonical(row)
            if chart and chart not in seen:
                output.append(row)
                seen.add(chart)
    return output


def _cutoff(meta):
    value = _mapping(meta.get('fileTimes')).get('mtime')
    if type(value) not in (int, float):
        return None
    try:
        return datetime.fromtimestamp(value, timezone.utc)
    except (ValueError, OverflowError, OSError):
        return None


def build_evidence(current, meta, *, authority, catalog_revision, r13_bundle, mapping,
                   baselines, pools, calculator, estimator, rating_path, as_of,
                   prediction_candidates=None):
    """Recompute current evidence; optionally predict selected M1 score rows.

    ``prediction_candidates`` maps mode to its already-ranked M1 rows. Only the
    first20 score rows per mode augment original goku/jinya rows, with at most80
    distinct chart predictions across the replay. Personal predictions
    always run existing R1.6 Core/B4 logic on the supplied current snapshot.

    Returned r13Rows are fresh baseline seeds filtered by current normalized
    match/training evidence. They are not frozen R1.3 outputs or historic vetoes.
    """
    records = current.get('songs', [])
    fingerprint = digest(current)
    score_revision = meta.get('scoreSha256')
    stats, songs, table = calculator.build_all_stats_from_records(records, json_path=rating_path)
    defaults, _ = calculator.identity_inputs()
    features = {(s['id'], s['level']): chart_feature(s) for s in songs.values()}
    structures, conflicts = _chart_features(r13_bundle)
    authority_charts = _mapping(authority.get('charts'))
    mappings = _mapping(mapping.get('charts'))
    prediction_candidates = prediction_candidates or {}
    cutoff = _cutoff(meta)
    modes, diagnostics, predictions = {}, [], {}
    for mode, baseline in baselines.items():
        rows = _unique_rows(baseline, pools.get(mode, []), prediction_candidates.get(mode, [])[:20])
        basis = mode[4:] if mode.startswith('six:') else None
        dimension = basis if basis != 'rating' else None
        reference = build_reference(stats, basis=basis, default_ids=defaults) if dimension else None
        player = dict(scope=dict(catalogRevision=catalog_revision, scoreRevision=score_revision),
                      referenceCharts=[], sourceSemantics='current PB snapshot; no technical competency claims')
        technical, personal, metadata = {}, {}, {}
        for row in rows:
            chart = canonical(row); key = f"{row['song_id']}:{row['level']}"
            official = _mapping(authority_charts.get(key))
            active = (_mapping(_mapping(official.get('policies')).get('cn_current_playable')).get('eligible') is True
                      and official.get('chartId') == chart)
            if not active:
                continue
            metadata[chart] = dict(course=row['level'], star=official.get('officialStar'),
                familyId='song:'+str(defaults.get(row['song_id'], row['song_id'])))
            if dimension:
                metadata[chart]['targetDimension'] = dimension
            structure = structures.get(chart, dict(status='unknown', reason='no_frozen_chart_extraction', features={}))
            binding = _mapping(structure.get('binding'))
            chart_scope = dict(canonicalChartId=chart, catalogRevision=catalog_revision,
                scoreRevision=score_revision, targetDimension=dimension,
                chartRevision=binding.get('chartRevision'), sourceHash=binding.get('sourceHash'))
            training = evaluate_training_match(dict(scope=chart_scope, technicalFeatures=structure),
                target_dimension=dimension, player_evidence=player, as_of=as_of)
            training['sixDimensionMatch'] = match_candidate(reference,
                features.get((row['song_id'], row['level'])), table, target_dimension=dimension)
            training['currentEvidenceScope'] = dict(catalogRevision=catalog_revision,
                scoreRevision=score_revision, currentFingerprint=fingerprint)
            technical[chart] = training
        seeds = [deepcopy(row) for row in baseline if not _technical_veto(row, technical)]
        modes[mode] = dict(technicalByChart=technical, personalByChart=personal,
            metadataByChart=metadata, r13Rows=seeds)
        requested = _unique_rows(baseline if mode in ('goku', 'jinya') else [],
                                 prediction_candidates.get(mode, [])[:20])
        for row in requested:
            chart = canonical(row)
            if (row.get('is_unplayed') is True or type(row.get('score')) is not int
                    or type(row.get('target_score')) is not int
                    or mode not in ('goku', 'jinya')):
                continue
            key = f"{row['song_id']}:{row['level']}"
            local = _mapping(mappings.get(key))
            frozen = _mapping(_mapping(structures.get(chart)).get('binding'))
            source = local if local.get('canonicalChartId') == chart and local.get('sourceHash') else frozen
            if chart not in metadata or not source.get('sourceHash'):
                diagnostics.append(dict(mode=mode, canonicalChartId=chart, status='unavailable',
                    reason='current_identity_availability_or_chart_source_missing'))
                continue
            if chart not in predictions and len(predictions) >= MAX_PERSONAL_ESTIMATES:
                diagnostics.append(dict(mode=mode, canonicalChartId=chart, status='not_generated', reason='bounded_prediction_budget'))
                continue
            if chart not in predictions:
                scope = dict(profile=fingerprint, region='CN', canonicalChartId=chart,
                    catalogRevision=catalog_revision, scoreRevision=score_revision,
                    portfolioRevision=fingerprint, availability='active',
                    sourceHash=source['sourceHash'], chartRevision=source.get('chartRevision'))
                predictions[chart] = generate_context(row, records, calculator=calculator,
                    estimator=estimator, scope=scope, feature_cutoff=cutoff, as_of=as_of)
            # Core stable/PB estimation is independent of the requested target.
            # Rebind each concrete action without recomputing the same chart.
            context = deepcopy(predictions[chart])
            if context['candidateSha256'] != digest(row):
                context['candidateSha256'] = digest(row)
                context['action']['target_score'] = row['target_score']
                context['action']['targetHash'] = target_hash(context['action'])
                context['diagnostics']['originalActionability'] = evaluate(
                    context['action'], context['evidence'], as_of=as_of)
            personal[chart] = context
            diagnostics.append(dict(mode=mode, canonicalChartId=chart, status='generated',
                diagnostics=personal[chart]['diagnostics']))
    return dict(modes=modes, diagnostics=dict(version=VERSION, currentFingerprint=fingerprint,
        scoreRevision=score_revision, catalogRevision=catalog_revision,
        reusedChartExtractions=len(structures), conflictingChartExtractions=conflicts,
        personalPredictionsGenerated=len(predictions), personalPredictionLimit=MAX_PERSONAL_ESTIMATES,
        featureCutoff=cutoff.isoformat() if cutoff else None,
        oldPlayerEvidenceReused=False, oldOwnerVetoesReused=False, oldPredictionEvidenceReused=False,
        predictionDetails=diagnostics,
        semantics='fresh player-relative evidence; frozen chart structure only; no new TJA reads'))
