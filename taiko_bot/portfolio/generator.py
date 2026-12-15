"""Generate frozen action pools once per player revision in a calculation worker."""
from collections import defaultdict
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

from . import achievement_p2, flag, flag_fit, pb
from .acceptance import digest
from .catalog_material import load_material
from .catalog_projection import current_structures
from .cn_shelf import offered_stars
from .composer import completed
from .contracts import ChartContext, PlayerSnapshot
from .crown import _count
from .full_specialist import evaluate_pool, select, SpecialistSelection
from .inputs import accepted_portfolio, action_id, action_row, player_inputs, read
from .scoring_policy import offline_roll_policy
from .specialist_p2_profile import _v2_profile


def _records(current):
    rows, conflicts = {}, set()
    for row in current.get('songs', []):
        if not isinstance(row, dict):
            continue
        song = _count(row, 'song_no' if 'song_no' in row else 'song_id')
        level = _count(row, 'level')
        if not song or level not in range(1,6):
            continue
        cid = f'song:{song}:course:{level}'
        if cid in rows and row != rows[cid]:
            conflicts.add(cid)
        rows[cid] = row
    return {c:r for c,r in rows.items() if c not in conflicts}, conflicts


def _charts(index, catalog, records, *, availability=offered_stars):
    from taiko_bot.recommendation_pilot.chart_identity_r19 import merge_family_ids
    from taiko_bot.runtime.player.center.recommendation_support.taiko_domain_adapter import identity_inputs
    index = current_structures(index, catalog, availability=availability)
    for row in index.values():
        row.pop('routes', None)
        if 'timing' in row:
            timing = row['timing'] = dict(row['timing'])
            timing.pop('allTimingTransitions', None)
            timing.pop('transitionPositions', None)
    defaults, _ = identity_inputs(catalog/'song_data.json')
    duplicates = defaultdict(list)
    for cid,r in index.items():
        if r.get('noteSignature'):
            duplicates[(r['course'],r['noteSignature'])].append(cid)
    families = merge_family_ids(defaults, [g for g in duplicates.values() if len(g)>1])
    charts = {}
    for cid,row in index.items():
        rec = records.get(cid,{})
        family = f"song:{families.get(row['song'],row['song'])}"
        charts[cid] = ChartContext(cid,family,row['title'],row['course'],row['stars'],_count(rec,'high_score'),
                                   rec,{'rhythm':{'sourceHash':row.get('sourceHash')}})
    return index, charts, defaults, families


def _specialist(charts, index, profile, history, conflicts, *, all_directions=False):
    axes, ratings, pools, _ = profile
    if not axes:
        return []
    weak = sorted((k for k,a in axes.items() if a['coverage']>=20 and a['relativeDeficit']>=.01),
                  key=lambda k:-axes[k]['relativeDeficit'])
    rows, ranks, _ = evaluate_pool(charts,index,ratings,pools,axes,history,conflicts)
    if all_directions:
        # R3 resolves all admitted directions jointly with the single-axis
        # sources, before a six-slot slate can remove a chart's other intents.
        choices = [(cid, axis) for axis, ids in ranks.items() for cid in ids]
        return SpecialistSelection(choices,rows,charts,weak,{}).generate(None).candidates
    choices = []
    # Keep several independently composed slates to absorb cross-module exclusions on rotation.
    for _ in range(4):
        selected = select(ranks,weak,charts,axes)
        if not selected:
            break
        choices.extend(selected)
        used = {charts[cid].family for cid,_ in selected}
        ranks = {k:[cid for cid in ranked if charts[cid].family not in used] for k,ranked in ranks.items()}
    return SpecialistSelection(choices,rows,charts,weak,{}).generate(None).candidates


def _cohort(descriptor, player, songs, current, snapshot):
    from da2.runtime import run_id
    online = run_id() is not None
    if not online and not descriptor.get('cohort'):
        return 'unavailable', {}
    from sakura_taiko_core.rating.v1 import aggregate_topN_value
    from taiko_bot.runtime.player.center.recommendation_support.score_calculator import compute_all_from_userdata_records
    rating = aggregate_topN_value(compute_all_from_userdata_records(current['songs'],songs/'rating_structured_with_ids.json'),
                                  'AI_rating',20)
    if online:
        from .pg_cohort import evidence
        meta = current.get('_meta') or {}
        return evidence(snapshot.charts, str(player), rating, datetime.fromisoformat(snapshot.as_of),
                        members=meta.get('merge_topology') or ())
    data = read(descriptor['cohort'])
    if data['playerId'] != player or data['ownerExcluded'] is not True:
        raise ValueError('cohort account exclusion binding mismatch')
    if abs(rating-data['ratingCenter'])>1e-6:
        return 'unavailable@'+data['revision'], {}
    return data['revision'], data['charts']


def _seed_scores(descriptor, player, snapshot, cohort):
    """Optional sealed input from the accepted offline scorer, only on the exact same revisions."""
    if not descriptor.get('scoreSeed'):
        return None, None
    data = read(descriptor['scoreSeed'])
    if (data['principal'],data['publication'],data['fingerprint'],data['catalog_revision'],data['cohort_revision']) != (
            player,snapshot.publication,snapshot.fingerprint,snapshot.catalog_revision,cohort):
        return None, None
    from .bot import valid_evidence
    actions = data['candidatePool']
    if not valid_evidence([{'goals':actions}],datetime.fromisoformat(snapshot.as_of)):
        return None, None
    return [dict(a, actionId=action_id(a)) for a in actions], data.get('scoreCoreVersion', 'unreported')


def _accepted_order(pool, bundle, player, snapshot):
    if not bundle or (bundle['principal'], bundle['publication'], bundle['fingerprint']) != (
            player, snapshot.publication, snapshot.fingerprint):
        return pool
    # Retain exact reviewed semantics when a reviewed action is still supported.
    ranked = {}
    for card in bundle['cards']:
        for action in card['goals']:
            if action['module'] != 'flag':
                ranked[action_id(action)] = action['rank']
    return sorted(pool,key=lambda a: ranked.get(a['actionId'], 10000))


def generate(root, player, publication, fingerprint, current, songs, observed_at):
    from taiko_bot.runtime.player.center.recommendation_support.score_line import published_scorelines
    with published_scorelines():
        return _generate(root, player, publication, fingerprint, current, songs, observed_at)


def _cold_scores(snapshot, current, songs, index, profile, families, cohort, rhythm, descriptor, archive,
                 player, observed_at):
    from .accepted_scores import protect
    from .score_inputs import score_charts

    with offline_roll_policy():
        scored = score_charts(snapshot, current, songs, families, cohort, rhythm,
                              descriptor.get('reviewedFamilies', []), datetime.fromtimestamp(observed_at, timezone.utc))
        axes, ratings, _, v2 = profile
        context = dict(flag_rows=flag.prepare(scored, records=current['songs'], songs_dir=songs),
                       flag_fit=flag_fit.prepare(scored, axes=axes, ratings=ratings,
                                                 rating_v2=v2['ratingV2'], structures=index))
        scored = replace(scored, context=context)
        flags = flag_fit.calibrate(scored, flag.generate(scored))
        return protect(scored, player, archive, (*pb.generate(scored).candidates, *flags.candidates))


def _generate(root, player, publication, fingerprint, current, songs, observed_at):
    from sakura_taiko_core import __version__ as core_version

    root, songs = Path(root), Path(songs)
    config = read(root / 'inputs' / 'catalog.json')
    descriptor = player_inputs(root, player)
    if fingerprint != digest(current):
        raise ValueError('different player fingerprint')
    material_header, material_index, rhythm = load_material(root, songs, config)
    catalog_revision = material_header['catalogRevision']
    # All four modules receive the same conflict-free records.
    records, ambiguous = _records(current)
    index, charts, defaults, families = _charts(material_index, songs, records)
    archive = accepted_portfolio(descriptor)
    current = dict(current, songs=list(records.values()))
    now = datetime.now(timezone.utc)
    snapshot = PlayerSnapshot(publication, fingerprint, catalog_revision, now.isoformat(), tuple(charts.values()), {})
    cohort_revision, cohort = _cohort(descriptor, player, songs, current, snapshot)
    profile = _v2_profile(current, songs / 'constants_id_v2.csv', snapshot.charts, defaults, set(),
                          include_reached_complex=True)
    scores, seed_core = _seed_scores(descriptor, player, snapshot, cohort_revision)
    score_source = 'matched-offline-scores' if scores is not None else 'current-core'
    if scores is None:
        actions = _cold_scores(snapshot, current, songs, index, profile, families, cohort, rhythm, descriptor,
                               archive, player, observed_at)
        scores = [action_row(charts[a.chart_id], a) for a in actions]
    crown = achievement_p2.prepare(snapshot,records=current['songs'],songs_dir=songs,feedback={})
    achievements = achievement_p2.generate(replace(snapshot,context={'achievement_p2':crown}),reserves=True)
    trainings = _specialist(charts,index,profile,descriptor.get('history',{}),ambiguous)
    pool = [a for a in scores if a['chart_id'] in charts and a['chart_id'] not in ambiguous]
    for a in pool:
        a['currentScore'] = charts[a['chart_id']].current_pb
    pool.extend(action_row(charts[a.chart_id],a) for a in (*trainings,*achievements.candidates)
                if a.chart_id not in ambiguous and not completed(a,charts[a.chart_id]))
    from .viewer_facts import freeze_parser_observation
    for action in pool:
        if action['module'] == 'specialist':
            freeze_parser_observation(action, index[action['chart_id']])
    return dict(candidatePool=_accepted_order(pool,archive,player,snapshot),catalogRevision=catalog_revision,
                cohortRevision=cohort_revision,coreVersion=core_version,scoringAssumption={'rollSpeedIPS':20},
                modelVersions={'pb':'R1.9.1','flag':flag_fit.VERSION,'specialist':'R2.0-full-catalog-complex',
                               'crown':'R2.0-phase2','v2Dataset':profile[3]['revision'],'scoreSource':score_source,
                               'scoreCore':seed_core or core_version})
