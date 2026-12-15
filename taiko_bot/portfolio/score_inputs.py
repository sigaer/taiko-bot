"""Rebind the existing grouped V1/V2 predictors and R1.9.1 policy to a new Publication."""
from collections import defaultdict
from dataclasses import replace
from functools import partial
from datetime import datetime
import re

from .score_parallel import score_splits

from taiko_bot.recommendation_pilot.intelligence_r19 import allowed_family, bucket, context_for, quantile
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


def _decisions(rows, sessions, scope, cutoff, now, features, rhythm, reviewed):
    # Same fit/select/audit and held-out family splits used by the accepted R1.9.1 inputs.
    families = {r['familyId'] for r in rows}
    families.update(sessions['V1'].family(s.song_id) for s in sessions['V1'].base.samples)
    contexts = sorted({context_for(r['familyId'], reviewed) for r in rows})
    compute = partial(_score_context, rows=rows, sessions=sessions, scope=scope, cutoff=cutoff,
                      now=now, features=features, rhythm=rhythm, reviewed=reviewed, families=families)
    return score_splits(contexts, compute)


def _score_context(context, *, rows, sessions, scope, cutoff, now, features, rhythm, reviewed, families):
    result = {}
    outer = {f for f in families if allowed_family(f, context, reviewed)}
    fit = {f for f in outer if bucket(f,'r19-calibration-role',5)<3}
    observations = defaultdict(list)

    def predict(chosen, allowed, *, save=False):
        return _observations(chosen, allowed=allowed, sessions=sessions, scope=scope, cutoff=cutoff,
                             now=now, features=features, collect_outputs=save)

    for excluded in [outer-fit, *({f for f in fit if bucket(f,'r19-inner-residual',3)==i} for i in range(3))]:
        subset = [r for r in rows if r['familyId'] in excluded]
        samples, _ = predict(subset, fit-excluded)
        for name, items in samples.items():
            observations[name].extend(items.values())
    calibrated = {name: ResidualCalibration(observations[name]) for name in sessions}
    profiles = {name: RhythmProfile(cal, rhythm) for name, cal in calibrated.items()}
    structures = {r['familyId']: rhythm[r['canonicalChartId']] for r in rows if r['familyId'] in fit
                  and rhythm.get(r['canonicalChartId'],{}).get('eligibleForProfile')}
    limits = structure_limits([dict(s['features'],maxBPM=s.get('maxBPM')) for s in structures.values()])
    chosen = [r for r in rows if context_for(r['familyId'],reviewed)==context]
    samples, pairs = predict(chosen,fit,save=True)
    for row in chosen:
        cid = row['canonicalChartId']
        pair = pairs[cid]
        quality = {name: cal.apply(samples[name][cid]) for name,cal in calibrated.items()}
        personal = combine({name: profile.match(samples[name][cid]) for name,profile in profiles.items()})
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
        decision = refine(row,previous,pair,quality,personal,simple,residuals,as_of=now)
        result[cid] = dict(row=row,decision=decision,prediction=pair,personal_rhythm=rhythm_fit)
    return result


def score_charts(snapshot, current, songs, families, cohort, rhythm, reviewed, cutoff):
    from taiko_bot.runtime.player.center.recommendation_support import score_calculator, score_estimator
    from .inputs import v2_dataset
    rows = [dict(canonicalChartId=c.chart_id,song_id=int(c.chart_id.split(':')[1]),level=c.course,
                 title=c.title,star=c.stars,currentPB=c.current_pb,familyId=c.family,
                 viewerUrl=f"https://viewer.sakura-bot.cn/songs/{c.chart_id.split(':')[1]}?difficulty={c.course}",
                 cohort=cohort.get(c.chart_id,{})) for c in snapshot.charts if c.current_pb and c.course in (4,5)]
    if not rows:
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
                           features,rhythm,set(reviewed))
    return replace(snapshot,charts=[replace(c,evidence={**c.evidence,**decisions[c.chart_id]})
                                    if c.chart_id in decisions else c for c in snapshot.charts])
