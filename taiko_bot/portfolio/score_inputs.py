"""Rebind the existing grouped V1/V2 predictors and R1.9.1 policy to a new Publication."""
from collections import defaultdict
from dataclasses import replace
from datetime import datetime
import re

from . import peer_difficulty
from .score_parallel import score_splits
from .score_capacity import worker_count
from .score_plan import folds, prediction_jobs

from taiko_bot.recommendation_pilot.intelligence_r19 import quantile
from taiko_bot.recommendation_pilot.personal_rhythm_r19 import RhythmProfile, combine
from taiko_bot.recommendation_pilot.prediction_r19 import GroupedCoreSession, GroupedV2Session
from taiko_bot.recommendation_pilot.residual_r19 import ResidualCalibration
from taiko_bot.recommendation_pilot.scoring_r18 import score_ceiling
from taiko_bot.recommendation_pilot.target_acceptance_r191 import refine
from taiko_bot.recommendation_pilot.target_engine_r19 import select_targets
from taiko_bot.recommendation_pilot.evidence_r191 import simple_structure, structure_limits


def _observations(rows, *, allowed, sessions, scope, cutoff, now, features, collect_outputs=False):
    for session in sessions.values():
        session.restrict(allowed)
    samples = defaultdict(dict)
    outputs = {}
    for row in rows:
        cid = row['canonicalChartId']
        pair = {}
        for name, session in sessions.items():
            target = row if name == 'V1' else cid
            try:
                prediction = session.predict(target, scope=scope, feature_cutoff=cutoff, as_of=now,
                                             explain=collect_outputs)
            except (ArithmeticError, KeyError, TypeError, ValueError) as error:
                # The offline evaluator also withdraws just the affected model/chart.
                prediction = dict(status='unavailable', reasonCodes=[type(error).__name__], evidence=None)
            prediction['familyId'] = row['familyId']
            pair[name] = prediction
        ceiling = row['scoreCeiling']
        feature = features.get((row['song_id'], row['level'])) or {}
        bpm = re.findall(r'\d+(?:\.\d+)?', str(feature.get('bpm', '')))
        controls = dict(ceiling=ceiling, density=feature.get('平均密度'), difficulty=feature.get('score'),
                        bpm=max(map(float,bpm)) if bpm else None, **(pair['V1'].get('sixDimensionDemand') or {}))
        for name, prediction in pair.items():
            pb = prediction.get('predictedPB')
            valid = prediction['status']=='available' and type(pb) is int and bool(ceiling) and row['currentPB']<=ceiling
            residual = row['currentPB']-pb if valid else None
            samples[name][cid] = dict(canonicalChartId=cid, familyId=row['familyId'], features=controls,
                course=row['level'], star=row['star'], predictedPB=pb, scoreCeiling=ceiling, valid=valid,
                residual=residual, normalizedResidual=residual/ceiling if valid else None)
        if collect_outputs:
            outputs[cid] = pair
    return samples, outputs


def _decisions(rows, sessions, scope, cutoff, now, features, rhythm, reviewed, *, prepare=None, independent=None, seal=False, prepare_targets=None, constants=None):
    families = {r['familyId'] for r in rows}
    families.update(sessions['V1'].family(s.song_id) for s in sessions['V1'].base.samples)
    plan = folds(rows, families, reviewed)
    jobs = prediction_jobs(plan)

    costs = {k: len(job[0]) for k, job in jobs.items()}
    if independent:
        costs['specialist'] = sum(costs.values())  # dedicated split, no PG reads

    def predict(key):
        if key == 'specialist':
            return {key: independent.specialist()}
        subset, allowed, save = jobs[key]
        return {key: _observations(subset, allowed=allowed, sessions=sessions, scope=scope,
                                   cutoff=cutoff, now=now, features=features, collect_outputs=save)}

    # Cohort evidence influences target selection, never base predictions.
    predicted = score_splits(list(costs), predict, prepare=prepare, costs=costs,
                             large_batch=bool(independent))
    if independent:
        independent.data.deep = predicted.pop('specialist')

    def score(name):
        fold = plan[name]
        observations = defaultdict(list)
        for i in range(len(fold.groups)):
            for model, items in predicted[name, i][0].items():
                observations[model].extend(items.values())
        samples, pairs = predicted[name, 'display']
        return _score_context(fold, rows, observations, sessions, samples, pairs, rhythm, now, harder)

    # Peer scores are complete once the predictions are back.
    harder = peer_difficulty.limits(rows, constants or {})

    # The parent can build the immutable ChartContext branches while children
    # calibrate their private copies. Keep raw pairs intact for serial replay.
    pairs = {}

    def seal_predictions():
        from .frozen_mapping import freeze
        for name in plan:
            for cid, pair in predicted[name, 'display'][1].items():
                pairs[cid] = freeze(pair) if seal else pair
        if prepare_targets:
            prepare_targets()

    decisions = score_splits(list(plan), score, prepare=seal_predictions)
    result = {}
    for fold in plan.values():
        for row in fold.chosen:
            cid = row['canonicalChartId']
            decision = decisions[cid]
            result[cid] = dict(row=row, decision=decision, prediction=pairs[cid],
                               personal_rhythm=decision['personalRhythm'])
    return result


def _score_context(fold, rows, observations, sessions, samples, pairs, rhythm, now, harder=None):
    result = {}
    fit = fold.fit
    calibrated = {name: ResidualCalibration(observations[name]) for name in sessions}
    profiles = {name: RhythmProfile(cal, rhythm) for name, cal in calibrated.items()}
    for model, profile in profiles.items():
        profile.prime(list(samples[model].values()))
    structures = {r['familyId']: rhythm[r['canonicalChartId']] for r in rows if r['familyId'] in fit
                  and rhythm.get(r['canonicalChartId'],{}).get('eligibleForProfile')}
    limits = structure_limits([dict(s['features'],maxBPM=s.get('maxBPM')) for s in structures.values()])
    for row in fold.chosen:
        cid = row['canonicalChartId']
        pair = pairs[cid]
        quality = {name: cal.apply(samples[name][cid], explain=False) for name,cal in calibrated.items()}
        personal = combine({name: profile.match(samples[name][cid], explain=False) for name,profile in profiles.items()})
        previous = select_targets(row,pair,quality,personal,variant='Full Model',ceiling=row['scoreCeiling'],as_of=now)
        structure = rhythm.get(cid,{})
        simple = simple_structure(structure,structure.get('maxBPM'),limits)
        residuals = {}
        for name,q in quality.items():
            matches = q['matches']
            ids = [r['familyId'] for r in matches]
            # Different courses of the same family can have different residuals.
            selected = {r['canonicalChartId'] for r in matches}
            by_chart = calibrated[name].residuals_by_chart
            values = [value for chart in selected for value in by_chart[chart]]
            residuals[name] = dict(families=ids, familyCount=len(ids), q75=quantile(values,.75))
        # Full calibration inputs go to refine. Scoring is complete for
        # these matches, so do not copy them again into each immutable chart.
        rhythm_fit = {'status': personal['status']}
        previous['personalRhythm'] = rhythm_fit
        previous['quality'] = {name: {k: v for k, v in q.items() if k != 'matches'}
                               for name, q in previous['quality'].items()}
        decision = refine(row,previous,pair,quality,personal,simple,residuals,as_of=now,owned=True)
        result[cid] = peer_difficulty.apply(row, decision, pair, (harder or {}).get(cid), now)
    return result


def score_charts(snapshot, current, songs, families, cohort, rhythm, reviewed, cutoff, *, prepare=None, prepare_targets=None):
    from taiko_bot.runtime.player.center.recommendation_support import score_calculator, score_estimator
    from .inputs import v2_dataset
    rows = [dict(canonicalChartId=c.chart_id,song_id=int(c.chart_id.split(':')[1]),level=c.course,
                 title=c.title,star=c.stars,currentPB=c.current_pb,familyId=c.family,
                 viewerUrl=f"https://viewer.sakura-bot.cn/songs/{c.chart_id.split(':')[1]}?difficulty={c.course}",
                 cohort=cohort.get(c.chart_id,{})) for c in snapshot.charts if c.current_pb and c.course in (4,5)]

    independent = prepare if prepare and len(rows) >= 800 and worker_count(large_batch=True) > 4 else None

    def prepare_evidence():
        if independent:
            independent.read_cohort()
        else:
            prepare()
        for row in rows:
            row['cohort'] = cohort.get(row['canonicalChartId'], {})

    if not rows:
        if prepare:
            prepare()
        if prepare_targets:
            prepare_targets()
        return snapshot
    v1 = GroupedCoreSession(current['songs'],calculator=score_calculator,estimator=score_estimator)
    v1.family_ids = families
    metadata = v1.base.chart_by_key
    ceilings = {key:score_ceiling(meta) for key,meta in metadata.items()}
    for row in rows:
        row['scoreCeiling'] = ceilings.get((row['song_id'],row['level']))
    dataset = v2_dataset(songs / 'constants_id_v2.csv')
    v2 = GroupedV2Session(rows,dataset=dataset,metadata=metadata,ceilings=ceilings,default_ids=families,
                          input_revision=snapshot.fingerprint)
    scope = dict(profile=snapshot.fingerprint,region='CN',catalogRevision=snapshot.catalog_revision,
                 scoreRevision=snapshot.fingerprint,portfolioRevision=snapshot.publication)
    features = {(int(r['id']),int(r['level'])):r for r in score_calculator.load_rating_config(songs/'rating_structured_with_ids.json')['songs'].values()
                if r.get('id') and r.get('level')}
    decisions = _decisions(rows,{'V1':v1,'V2':v2},scope,cutoff,datetime.fromisoformat(snapshot.as_of),
                           features,rhythm,set(reviewed), prepare=prepare_evidence if prepare else None,
                           seal=True, independent=independent, prepare_targets=prepare_targets,
                           constants={key: item.main_constant for key, item in dataset.song_map.items()})
    return replace(snapshot,charts=[replace(c,evidence={**c.evidence,**decisions[c.chart_id]})
                                    if c.chart_id in decisions else c for c in snapshot.charts])
