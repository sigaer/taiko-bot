"""Join existing public and extracted indexes; read only one authorized Publication."""
from collections import Counter
from dataclasses import replace

from scripts.recommendation_pilot.portfolio_inputs import check, check_file, load, recent_changes, scoped_authority
from scripts.recommendation_pilot.real_owner_review import capture, digest
from scripts.recommendation_pilot.snapshot_r17 import _index, _integer
from taiko_bot.portfolio.bot import catalog_stamp
from taiko_bot.portfolio.contracts import ChartContext, PlayerSnapshot


def cached_charts(current, authority, features, old_rows, rhythms, titles, default_ids):
    # Both Rating datasets join to the existing public chart index. No TJA traversal.
    records,diagnostics=_index(current)
    ambiguous=set(diagnostics['ambiguousCharts'])
    lookup={(int(r['id']),int(r['level'])):r for r in features['songs'].values() if r.get('id') and r.get('level')}
    families={r['song_id']:r['familyId'] for r in old_rows}
    old_by_chart={r['canonicalChartId']:r for r in old_rows}
    charts=[]
    excluded=Counter()
    for entry in authority.values():
        cid=entry['chartId']
        sid,course=entry['sourceSongId'],entry['difficulty']
        if (not entry['exists'] or entry['policies']['cn_current_playable']['eligible'] is not True
                or cid!=f'song:{sid}:course:{course}' or cid in ambiguous or entry['officialStar'] is None):
            excluded['unavailable_or_unbound']+=1
            continue
        record=records.get(cid,{})
        feature=lookup.get((sid,course),{})
        if not record and not feature and cid not in rhythms:
            # Rating V2 can independently cover a chart without a V1 feature.
            if course not in (4,5):
                continue
        pb=_integer(record.get('high_score'))
        old=old_by_chart.get(cid,{})
        if old:
            check(old['currentPB']==pb and old['level']==course and old['song_id']==sid,
                  'scoring ceiling belongs to a different chart or score observation')
        charts.append(ChartContext(cid,families.get(sid,families.get(default_ids.get(sid),f'song:{default_ids.get(sid,sid)}')),titles.get(str(sid)) or cid,
            course,int(entry['officialStar']),pb,record,
            dict(feature=feature,rhythm=rhythms.get(cid,{}),row={'scoreCeiling':old.get('scoreCeiling')})))
    return charts,dict(excluded)


def attach_crown_observations(charts, source, archive):
    """Verified attempt windows are separate from accumulated Publication score rows."""
    for key in ('principal','publication','fingerprint','catalog_revision'):
        check(source.get(key)==archive[key],'crown attempt file belongs to a different player or revision')
    windows=source['charts']
    result=[]
    for chart in charts:
        window=windows.get(chart.chart_id)
        if window:
            action=window['action']
            check(action.get('canonicalChartId')==chart.chart_id and action.get('profile')==archive['fingerprint'],
                  'crown attempt has a different chart or player profile')
            check(isinstance(window.get('evidence'),dict) and isinstance(window['evidence'].get('crown'),dict),
                  'invalid dedicated crown observations')
            chart=replace(chart,evidence={**chart.evidence,'crown_attempts':window})
        result.append(chart)
    return result


def prepare(args, archive, feedback, now):
    from taiko_bot.portfolio import stimulus_p2, specialist_p2, achievement_p2
    from taiko_store.publication import PublicationStore
    songs=args.center/'songs'
    revision=catalog_stamp(songs)
    check(revision==archive['catalog_revision'],'catalog differs from frozen Owner scope')
    store=PublicationStore(args.center/'userdata',archive['principal'])
    current,meta=capture(store)
    check(archive['publication_view']==digest(meta['publication']) and
          meta['publication']['commitId']==archive['publication'] and digest(current)==archive['fingerprint'],
          'authorized latest Publication differs from accepted portfolio')
    # The private R1.9.1 manifest binds the cached sequence stream and rhythm/identity index.
    baseline=load(args.r191)
    check_file(args.prepared,baseline['source']['inputSHA256'])
    check_file(args.sequences,baseline['source']['hashes'][str(args.sequences)])
    rows=baseline['rows']
    del baseline
    prepared=load(args.prepared)
    rhythms=prepared['rhythm']
    check_file(args.predictions,prepared['sourceHashes'][str(args.predictions)])
    del prepared
    provenance=load(args.predictions)['source']
    check(provenance['currentFingerprint']==archive['fingerprint'],'unbound cached structure evidence')
    check_file(args.r172,provenance['hashes'][str(args.r172)])
    check_file(songs/'constants_id_v2.csv',provenance['hashes'][str(songs/'constants_id_v2.csv')])
    authority,agents,legacy,intelligence,source,titles=scoped_authority(load(args.r172))
    del agents
    check(intelligence['fingerprint']==archive['fingerprint'],'unbound historical Rating V1 list')
    for name,row in source['publicInputManifest'].items():
        check_file(songs/name,row['sha256'])
    rating=songs/'rating_structured_with_ids.json'
    from taiko_bot.runtime.player.center.recommendation_support.taiko_domain_adapter import identity_inputs
    defaults,_=identity_inputs(songs/'song_data.json')
    charts,excluded=cached_charts(current,authority,load(rating),rows,rhythms,titles,defaults)
    if args.crown_observations:
        charts=attach_crown_observations(charts,load(args.crown_observations),archive)
    snapshot=PlayerSnapshot(archive['publication'],archive['fingerprint'],revision,now.isoformat(),charts,{})
    recent=recent_changes(store,meta,current,now)
    stimuli=stimulus_p2.prepare(args.sequences,charts)
    training=specialist_p2.prepare(current,rating,songs/'constants_id_v2.csv',charts,
                legacy_by_dimension=legacy,recent_changes=recent,stimuli=stimuli,feedback=feedback)
    achievement=achievement_p2.prepare(snapshot,records=current['songs'],songs_dir=songs,feedback=feedback)
    snapshot=replace(snapshot,context={'specialist_p2':training,'achievement_p2':achievement,'score_revision':meta['scoreSha256']})
    return snapshot,store,meta,stimuli,dict(official=source['catalogRefresh']['officialSource'],
        cachedEligible=len(charts),excluded=excluded,observedChanges=len(recent),publication=meta['publication'])
