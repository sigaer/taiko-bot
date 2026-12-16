"""Anonymous references for one chart or the played charts in a new decision."""
from collections import defaultdict
from datetime import datetime, timezone
from math import isfinite

from da2 import catalog, runtime
from da2.score_repo import ScoreRepository
from taiko_bot.catalog_identity import canonical_song_id
from taiko_bot.recommendation_pilot.local_cohort_r172 import LocalCohortIndex, _reference
from taiko_bot.recommendation_pilot.rating_mapping_r14 import kernel_weight
from .acceptance import digest
from .r3_facts import ICONS

VERSION = 'pg-current-pb-v1'


def _members(cur, run, docs, at, excluded, aliases, rating_center):
    docs = {d.document_id: d for d in docs.values()
            if d.source_id not in excluded and d.writer_source in ('wahlap', 'hiroba')
            and d.source_id.isascii() and d.source_id.isdecimal()
            and (len(d.source_id) == 12 if d.writer_source == 'hiroba' else 5 <= len(d.source_id) <= 11)
            and d.source_account in (None, d.source_id)
            and d.full_state in ('full', 'unknown') and d.mtime_ns <= at.timestamp() * 1e9}
    if not docs:
        return {}, {}, set(), set()
    # Read the latest measurement before detoasting the large BXX payload.
    # Never substitute a previous day from another score revision.
    cur.execute("""SELECT document_id, payload->'rating' FROM (
        SELECT DISTINCT ON (d.document_id) d.document_id,d.digest,m.payload
        FROM score.document_key d JOIN score.daily_measurement m USING(run_id,partition_key,source_id)
        WHERE d.run_id=%s AND d.document_id=ANY(%s) AND m.namespace='v1-top20'
          AND m.day <= (%s AT TIME ZONE 'Asia/Shanghai')::date
        ORDER BY d.document_id,m.day DESC
    ) latest WHERE payload#>>'{bxx,source}'=digest AND jsonb_typeof(payload->'rating')='number'""",
                (run, list(docs), at))
    ratings = {key: value for key, value in cur if isfinite(value) and value > 0}
    if rating_center is not None:
        docs = {k: docs[k] for k, value in ratings.items() if kernel_weight(value, rating_center) > 0}
    # Some complete pre-flag upstreams have no source_account. Require the
    # matching game profile, the original writer, and an intact, non-delta array.
    cur.execute("""SELECT document_id, path, kind, text_value, integer_value, boolean_value
        FROM score.field_value_compact WHERE document_id=ANY(%s) AND
        (path IN ('/profile/userid','/_meta/source','/songs','/songs_removed','/_meta/full',
                  '/_meta/merge_topology','/_meta/mergeTopology','/_meta/member_ids')
         OR path LIKE '/songs/%%/_manual_override')""", (list(docs),))
    fields, edits = defaultdict(dict), set()
    for key, path, kind, text, integer, flag in cur:
        if path.endswith('/_manual_override'):
            if flag is not False:
                edits.add((key, int(path.split('/')[2])))
        else:
            fields[key][path] = (kind, text, integer, flag)
    members = {}
    for key, d in docs.items():
        f = fields[key]
        if (f.get('/profile/userid', (None, None))[1] == d.source_id
                and f.get('/_meta/source', (None, None))[1] == d.writer_source
                and f.get('/songs', (None,))[0] == 'array'
                and ('/_meta/full' not in f or f['/_meta/full'][3] is True)
                and all(k not in f or f[k][:3] == ('array', None, 0)
                        for k in ('/songs_removed','/_meta/merge_topology','/_meta/mergeTopology','/_meta/member_ids'))):
            members[key] = d
    unknown = [key for key, doc in members.items() if doc.full_state == 'unknown']
    if unknown:
        cur.execute("""SELECT document_id, count(*), bool_and(operation='upsert' AND song_no IS NOT NULL
                        AND level BETWEEN 1 AND 5) FROM score.chart_score_compact
                        WHERE document_id=ANY(%s) GROUP BY document_id""", (unknown,))
        valid = {key for key, n, ok in cur if ok and n == fields[key]['/songs'][2]}
        for key in set(unknown) - valid:
            del members[key]
    cur.execute("""SELECT taiko_id, song_no, level FROM score.web_song_locks
                   WHERE run_id=%s AND is_locked=1""", (run,))
    locks = {(source, canonical_song_id(song, aliases), level) for source, song, level in cur}
    # A locked or edited chart can influence top-20 even on an unrelated chart.
    mixed = {source for source, _, _ in locks} | {docs[key].source_id for key, _ in edits}
    ratings = {k: v for k, v in ratings.items() if k in members and members[k].source_id not in mixed}
    return members, ratings, locks, edits


def _achievement(source, plays, clears, fcs, dfs, icon):
    # Never infer an achievement from the judgments of the PB attempt.
    rank = ICONS.get(icon) if source == 'hiroba' else None
    if not (plays and plays > 0) and rank is None:
        return None
    earned = (3 if dfs and dfs > 0 else 2 if fcs and fcs > 0 else
              1 if clears and clears > 0 else 0)
    if rank is not None:
        return None if rank < earned else (rank >= 1, rank >= 2, rank >= 3)
    return (True if earned >= 1 else False if clears is not None else None,
            True if earned >= 2 else False if fcs is not None else None,
            True if earned >= 3 else False if dfs is not None else None)


def _conditioned(facts, ratings, center):
    # _read has already resolved aliases, excluded the owner and all conflicts,
    # and deduplicated account/chart pairs, including conflicting achievements.
    weights = {key: kernel_weight(value, center) for key, value in ratings.items()}
    pairs = defaultdict(list)
    for (key, chart), fact in facts.items():
        score = fact[0]
        if type(score) is int and score > 0:
            pairs[chart].append((score, weights[key]))
    return {_identity(*chart): _reference(values) for chart, values in pairs.items()}


def _read(keys, at, excluded, aliases, center, *, near_only):
    with runtime.session('score', readonly=True) as cur:
        run = runtime.run_id()
        current = ScoreRepository.current_documents(cur, run)
        members, ratings, locks, edits = _members(cur, run, current, at, excluded, aliases, center if near_only else None)
        omissions = {}
        if near_only:
            members = {k: members[k] for k in ratings}
        else:
            # Count sources, never bindings or chart rows. Only the single-chart
            # query reports these aggregates. Recommendations keep no source IDs.
            own = len(current.keys() & excluded)
            omissions = dict(owner=own, unverifiedSource=len(current) - own - len(members), editedOrConflicting=0)
        songs = {song for song, _ in keys}
        songs.update(old for old, new in aliases.items() if new in songs)
        if not members or not songs:
            return ({} if near_only else []), {}, omissions
        cur.execute("""SELECT document_id,ordinal,song_no,level,high_score,stage_cnt,
                              clear_cnt,full_combo_cnt,dondaful_combo_cnt,hiroba_crown
                       FROM score.chart_score_compact
                       WHERE document_id=ANY(%s) AND ltrim(song_no, '0')=ANY(%s) AND level=ANY(%s)
                         AND operation='upsert' AND highscore_mode=0""",
                    (list(members), [str(s) for s in songs], list({level for _, level in keys})))
        rows = cur.fetchall()
    facts, conflicts = {}, set()
    for key, ordinal, song, level, score, plays, clears, fc, df, icon in rows:
        doc = members[key]
        chart = canonical_song_id(song, aliases), level
        if chart not in keys:
            continue
        pair = key, chart
        if (key, ordinal) in edits or (doc.source_id, *chart) in locks:
            conflicts.add(pair)
            continue
        crowns = _achievement(doc.writer_source, plays, clears, fc, df, icon)
        if crowns is None:
            continue
        fact = (score, *crowns)
        if pair in facts and facts[pair] != fact:
            conflicts.add(pair)
        else:
            facts[pair] = fact
    for pair in conflicts:
        facts.pop(pair, None)
    if near_only:
        return _conditioned(facts, ratings, center), {}, omissions
    omissions['editedOrConflicting'] = len(conflicts)
    players = {k: dict(accountId=d.source_id, rating=ratings.get(k), charts=[]) for k, d in members.items()}
    totals = defaultdict(lambda: dict(played=0, clear=0, fullCombo=0, dondafulCombo=0))
    for (key, chart), (score, clear, fc, df) in facts.items():
        row = totals[chart]
        row['played'] += 1
        for name, achieved in (('clear',clear), ('fullCombo',fc), ('dondafulCombo',df)):
            row[name] += int(achieved is True)
        if score and score > 0:
            players[key]['charts'].append(dict(canonicalChartId=_identity(*chart), score=score,
                                               clear=clear, fullCombo=fc, dondafulCombo=df))
    return list(players.values()), totals, omissions


def _identity(song, course):
    return f'song:{song}:course:{course}'


def chart_distribution(song, course, *, rating_center, owner_id=None):
    """Current official game accounts. Zero-score plays count only towards attainments."""
    aliases = catalog.aliases()
    chart = canonical_song_id(song, aliases), course
    if not isinstance(chart[0], int) or chart[0] <= 0 or course not in range(1, 6):
        raise ValueError('invalid chart')
    players, totals, omissions = _read({chart}, datetime.now(timezone.utc), {owner_id}, aliases,
                                       rating_center, near_only=False)
    result = LocalCohortIndex(players).query(_identity(*chart), owner_id=owner_id, rating_center=rating_center)
    counts = totals.get(chart, dict(played=0, clear=0, fullCombo=0, dondafulCombo=0))
    positive = result['overall']['distinctPlayerCount']
    # Disjoint steps, from current sources to plays, positive PBs and matched peers.
    omissions.update(noVerifiedNormalPlay=len(players) - counts['played'] - omissions['editedOrConflicting'],
                     noPositiveScore=counts['played'] - positive,
                     noMatchingRating=positive - result['conditioned']['distinctPlayerCount'])
    result.update(counts=counts, exclusions=omissions,
                  ratingDefinition='v1-top20 matched to current document', sampleVersion=VERSION)
    return result


def evidence(charts, owner, center, at, *, members=()):
    """One read per new decision. Near peers only. No player IDs leave this function."""
    keys = {(int(c.chart_id.split(':')[1]), c.course): c for c in charts
            if c.current_pb and c.current_pb > 0 and c.course in (4, 5)}
    if not keys or not center or not isfinite(center):
        return 'unavailable', {}
    aliases = catalog.aliases()
    scores, _, _ = _read(keys, at, {owner, *members}, aliases, center, near_only=True)
    result = {cid: dict(source='local-userdata', **row) for cid, row in scores.items()}
    return VERSION + '/' + digest([center, result]), result
