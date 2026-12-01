"""Bounded R2 input joins. Read existing ledgers, one owner and at most one parent."""
from dataclasses import replace
from datetime import datetime, timezone
import fcntl
import json
from pathlib import Path

from scripts.recommendation_pilot.evaluate_r172 import file_hash
from scripts.recommendation_pilot.real_owner_review import capture, digest
from scripts.recommendation_pilot.snapshot_r17 import _index, _integer, diff_scores
from taiko_bot.portfolio.bot import catalog_stamp
from taiko_bot.portfolio.contracts import ChartContext, CohortEvidence, PlayerSnapshot


def load(path):
    with path.open(encoding='utf-8') as stream:
        return json.load(stream)


def check(value, message):
    if not value:
        raise ValueError(message)


def check_file(path, expected):
    check(file_hash(path) == expected, 'input revision changed: ' + path.name)


def recent_changes(store, meta, current, now):
    from taiko_store.reader import ScoreReadView
    with (store.base/'lock').open('rb') as lock:
        fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
        check(not (store.base/'pending.json').exists(), 'Publication pending')
        store._mode, store._lease_token = 'shared', object()
        try:
            view = store.reader()
            check(view.publication == meta['publication'], 'Publication advanced')
            parent_id = view.manifest.get('previousCommitId')
            if not parent_id:
                return []
            try:
                parent = store._read_json(store.commits/(parent_id+'.json'))
            except FileNotFoundError:
                return []
            store._validate_manifest(parent)
            check(parent['commitId']==parent_id and parent['sequence']+1==view.publication['sequence'],
                  'inconsistent Publication parent')
            prior = ScoreReadView(store, parent, store._lease_token)
            observed = (prior.file_times('current')['mtime'], meta['fileTimes']['mtime'])
            if not now.timestamp()-30*86400 <= observed[0] <= observed[1] <= now.timestamp():
                return []
            return diff_scores(prior.decoded(), current)['changes']
        finally:
            store._mode, store._lease_token = None, None


def scoped_authority(report):
    source = report['source']['catalogRefresh']['officialSource']
    check(source['complete'] and source['source']=='https://wl-taiko.wahlap.net/api/user/all/songs',
          'complete Wahlap Song API authority required')
    legacy = {m[4:]:r['localPreferred']['models']['M0'] for m,r in report['runs'].items()
              if m.startswith('six:') and m!='six:rating'}
    return (report['authority'], report['agentCharts'], legacy, report['latestIntelligence'],
            report['source'], report['titles'])


def build_charts(current, authority, legacy, baseline, rhythms, features, agent_scores, titles):
    records, ambiguity = _index(current)
    ambiguous = set(ambiguity['ambiguousCharts'])
    rows = {r['canonicalChartId']:r for r in baseline['rows']}
    shortlist = {f"song:{r['song_id']}:course:{r['level']}" for ranked in legacy.values() for r in ranked}
    catalog_features = {(int(r['id']),int(r['level'])):r for r in features['songs'].values()
                        if r.get('id') and r.get('level')}
    charts = []
    played = set()
    for cid in sorted((set(records) | shortlist)-ambiguous):
        song, level = map(int, cid.split(':')[1::2])
        official = authority.get(f'{song}:{level}', {})
        if not (official.get('exists') is True and official.get('chartId')==cid and
                official['sourceSongId']==song and official['difficulty']==level and
                official['policies']['cn_current_playable']['eligible'] is True):
            continue
        record = records.get(cid,{})
        pb = _integer(record.get('high_score'))
        if record and (pb is None or pb <= 0):
            continue
        row = rows.get(cid, {})
        if record:
            played.add(cid)
            check(row.get('currentPB')==pb, 'missing or stale played-chart evidence')
        local = row.get('cohort', {})
        check(not local.get('sourcesMerged') and local.get('source') in (None, 'local-userdata'),
              'overlapping populations cannot be pooled')
        evidence = dict(row=row, decision=baseline['decisions'].get(cid, {}),
                        prediction=baseline['predictionSnapshot'].get(cid, {}),
                        personal_rhythm=baseline['rhythmEvidence'].get(cid, {}),
                        rhythm=rhythms.get(cid, {}), feature=catalog_features.get((song,level), {}))
        stars = official.get('officialStar')
        if stars is None:
            continue
        charts.append(ChartContext(cid, row.get('familyId', f'song:{song}'),
            titles.get(str(song)) or row.get('title') or cid, level, int(stars), pb, record,
            evidence, CohortEvidence(local if local.get('source') else {}, agent_scores.get(cid,{}))))
    check(played==set(rows), 'all-played pool differs from frozen PB input')
    return charts


def prepare(args, baseline, now, *, replay_songs=None):
    from taiko_store.publication import PublicationStore
    from taiko_bot.portfolio import flag, specialist, crown
    from scripts.recommendation_pilot.predict_v1_r18 import offline_roll_policy
    # Validate the actual chain from the Owner's accepted ledger to the score/calibration inputs.
    check(baseline['schema']=='bot-r1.9.1-final-acceptance/1', 'unknown baseline')
    check_file(args.prepared, baseline['source']['inputSHA256'])
    check_file(args.predictions, baseline['source']['hashes'][str(args.predictions)])
    prediction_source = load(args.predictions)['source']
    songs = replay_songs or args.center/'songs'
    check_file(songs/'constants_id_v2.csv', prediction_source['hashes'][str(args.center/'songs/constants_id_v2.csv')])
    for source in (args.r173, args.r172):
        check_file(source, prediction_source['hashes'][str(source)])
    anchor = load(args.r173)['source']
    authority, agents, legacy, intelligence, source, titles = scoped_authority(load(args.r172))
    check(anchor['priorReportSha256']==prediction_source['hashes'][str(args.r172)] and
          anchor['localSnapshotRevision']==source['localSnapshotRevision'], 'Cohort provenance mismatch')
    for name, row in anchor['publicInputs'].items():
        check_file(args.core_inputs/'songs'/name, row['sha256'])
    for name, row in anchor['publicSourceInputs'].items():
        check_file(songs/name, row['sha256'])
    revision = catalog_stamp(songs)
    store = PublicationStore(args.center/'userdata', anchor['player']['playerId'])
    current, meta = capture(store)
    fingerprint = digest(current)
    check(meta['publication']==anchor['player']['publication'] and
          fingerprint==anchor['currentFingerprint']==intelligence['fingerprint']==prediction_source['currentFingerprint']
          and meta['scoreSha256']==intelligence['scoreRevision'], 'fresh player evidence required')
    recent = recent_changes(store, meta, current, now)
    rating_path = args.core_inputs/'songs/rating_structured_with_ids.json'
    charts = build_charts(current, authority, legacy, baseline, load(args.prepared)['rhythm'],
                          load(rating_path), agents, titles)
    snapshot = PlayerSnapshot(meta['publication']['commitId'], fingerprint, revision, now.isoformat(), charts, {})
    with offline_roll_policy():
        flag_inputs = flag.prepare(snapshot, records=current['songs'], songs_dir=args.core_inputs/'songs')
        crown_inputs = crown.prepare(snapshot, records=current['songs'], songs_dir=args.core_inputs/'songs')
        training = specialist.prepare(current, rating_path, charts, recent_changes=recent, legacy_by_dimension=legacy)
    context = dict(flag_rows=flag_inputs, crown=crown_inputs, specialist=training, rating=intelligence['rating'])
    snapshot = replace(snapshot, context=context)
    return snapshot, store, meta, dict(official=source['catalogRefresh']['officialSource'],
        rating=intelligence['rating'], local_revision=source['localSnapshotRevision'], agent_revision=source['agentContentSha256'],
        recent_changes=len(recent), legacy=legacy, latest_sequence=meta['publication']['sequence'])
