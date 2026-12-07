"""Aggregate point-in-time crown sensitivity and single-play clear calibration.

Inputs are immutable manifests pinned during Gate 1. Private chart/account evidence
stays in memory. This runner writes one aggregate JSON file.
"""
import argparse
import base64
from collections import Counter, defaultdict
from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from sakura_taiko_core.rating.v1 import aggregate_topN_value
from taiko_bot.portfolio.acceptance import digest
from taiko_bot.portfolio.crown import _count
from taiko_bot.portfolio.outcomes import source_time, observe, source_interval_delta
from taiko_bot.portfolio.r3_quality_crown import df_numeric
from taiko_bot.portfolio.r3_quality_scores import metadata, valuable
from taiko_bot.runtime.player.center.recommendation_support.score_calculator import compute_all_from_userdata_records


def image(home, account, snap):
    path = home / 'commits' / (snap + '.json')
    if not path.exists():
        return None
    manifest = json.loads(path.read_bytes())
    assert manifest['commitId'] == snap and manifest['identity'] == account
    if 'current' not in manifest['files']:
        return None
    key = manifest['files']['current']['sha256']
    obj = home / 'objects' / key
    if not obj.exists():
        return None
    raw = obj.read_bytes()
    assert sha256(raw).hexdigest() == key
    return manifest, json.loads(raw)


def rating_band(data, songs):
    rr = compute_all_from_userdata_records(data['songs'], songs / 'rating_structured_with_ids.json')
    value = aggregate_topN_value(rr, 'AI_rating', 20) if rr else None
    return ('unknown' if value is None else '<6' if value < 6 else '6-9' if value < 9
            else '9-12' if value < 12 else '12+')


def score_probe(actions, rows, account_source, catalog, observed):
    for a in actions:
        if a['module'] != 'pb':
            continue
        pb, stable = a['currentScore'], a['target']
        details = a['evidence']['details']
        models = details.get('models') or {}
        selected = models.get(details.get('stableSource'), {})
        residual = selected.get('residual')
        if residual is None:
            values = [m['residual'] for m in models.values() if isinstance(m.get('residual'),(int,float))]
            residual = max(values,default=None)
        for band in ('all','current>=950k' if pb >= 950000 else 'current<950k'):
            counts = observed[band]
            counts['archivedPB'] += 1
            counts['floorOnly'] += stable >= 760000
            for fixed in (1000,3000,5000):
                counts[f'floorPlusFixed{fixed}'] += stable >= 760000 and stable-pb >= fixed
            counts['floorPlusAdaptive'] += valuable(pb,stable,details.get('scoreCeiling'),residual)
    if account_source == 'wahlap':
        for rec in rows:
            if _count(rec,'best_score_rank') != 1:
                continue
            raw = catalog.get((_count(rec,'song_no'),_count(rec,'level'))) or {}
            first = (raw.get('rating_scores') or {}).get('baicui')
            pb = _count(rec,'high_score')
            if type(first) is int and type(pb) is int and pb > 0:
                observed['rankOneEvidence']['boundPositivePB'] += 1
                observed['rankOneEvidence']['scoreBelowFirstBadge'] += pb < first


def df_probe(actions, baseline, data, songs, catalog, groups, ablation):
    old = [a for a in actions if a['module'] == 'crown']
    if not old:
        return
    band = rating_band(data, songs)
    mastered = sum((_count(r, 'dondaful_combo_cnt') or 0) > 0 for r in data['songs'])
    capability = '0' if not mastered else '1-9' if mastered < 10 else '10+'
    # Isolate changes in qualification and ordering on exactly the archived pool.
    # This shadow slate has no cross-module replacements outside those archived reserves.
    tagged = []
    for a in old:
        frozen = baseline[a['chart_id']]
        record = frozen['record']
        cid = a['chart_id'].split(':')
        raw = catalog.get((int(cid[1]),int(cid[3])), {})
        notes = raw.get('max_combo') or 0
        kind = a['kind']
        ok, ng = (_count(record,k) for k in ('ok_cnt','ng_cnt'))
        good = _count(record,'good_cnt')
        keep = True
        if kind == 'dondaful_combo':
            keep = (df_numeric(good, ok, ng, notes) and raw.get('branching') is False and
                    frozen.get('source') == 'wahlap' and _count(record,'stage_cnt') == 1 and
                    _count(record,'full_combo_cnt') == 1 and _count(record,'dondaful_combo_cnt') == 0
                    and _count(record,'combo_cnt') == notes)
            gap = ok / notes if ok is not None and notes else 1.
        elif kind == 'full_combo':
            combo = _count(record,'combo_cnt')
            gap = max(ng, notes-combo) / notes if ng is not None and combo is not None and notes else 1.
        else:
            gap = a['evidence']['details'].get('core', {}).get('primary',1.)
        readiness = (a['evidence'].get('b4') or {}).get('actionability', {}).get('readiness')
        rank = ({'ready_now':0,'reasonable_stretch':1}.get(readiness,2), gap,
                ok if kind == 'dondaful_combo' and ok is not None else 0,
                -a['evidence']['details'].get('core',{}).get('index',0), a['chart_id'])
        tagged.append((a,keep,rank))
    base_ids = set()
    for strict,rerank in ((False,False),(False,True),(True,False),(True,True)):
        candidates = [r for r in tagged if not strict or r[1]]
        if rerank:
            candidates.sort(key=lambda r:r[2])
        families, slate = set(), []
        for a, _, _ in candidates:
            if a['family'] not in families and len(slate) < 4:
                slate.append(a)
                families.add(a['family'])
        if not strict and not rerank:
            base_ids = {a['actionId'] for a in slate}
        counts = ablation[f'strict={strict}/rerank={rerank}']
        counts['slates'] += 1
        counts['vacancies'] += 4 - len(slate)
        for a in slate:
            counts[a['kind']] += 1
            if a['actionId'] not in base_ids:
                counts['replacement/' + a['kind']] += 1
    for a in old:
        if a['kind'] != 'dondaful_combo':
            continue
        rec = baseline[a['chart_id']]['record']
        cid = a['chart_id'].split(':')
        raw = catalog.get((int(cid[1]), int(cid[3])), {})
        notes = raw.get('max_combo')
        good, ok, ng = (_count(rec, k) for k in ('good_cnt','ok_cnt','ng_cnt'))
        length = 'unknown' if not notes else '<200' if notes < 200 else '200-599' if notes < 600 else '600+'
        fc = (_count(rec, 'full_combo_cnt') or 0) > 0 and _count(rec, 'dondaful_combo_cnt') == 0
        strata = ('all', 'rating/' + band, 'notes/' + length, 'df-owned/' + capability)
        for group in strata:
            counts = groups[group]
            counts['old'] += 1
            for abs_max in (1, 2, 3, 5, None):
                for rate_max in (3, 5, 10, None):
                    ok_num = fc and df_numeric(good, ok, ng, notes, max_ok=abs_max, max_permille=rate_max)
                    counts[f'abs={abs_max}/permille={rate_max}'] += int(ok_num)
            joint = fc and df_numeric(good, ok, ng, notes)
            counts['singlePlayNumeric'] += int(joint and _count(rec, 'stage_cnt') == 1
                and _count(rec, 'combo_cnt') == notes and raw.get('branching') is False)
            counts['shortOneOk'] += int(bool(notes and notes < 200 and ok == 1 and ng == 0))


def labels(account, previous, current, start, end, counts, results, catalog, identities):
    if start >= end:
        return
    entries = [r for r in current.get('songs', ()) if _count(r,'level') in range(1,6) and _count(r,'song_no')]
    ids = {f"song:{_count(r,'song_no')}:course:{_count(r,'level')}" for r in entries}
    old = observe(previous, ids, require_unique=True)
    new = observe(current, ids, require_unique=True)
    for cid, observation in new.items():
        before = old[cid]
        if before['state'] != 'present' or observation['state'] != 'present':
            continue
        at = source_time(observation.get('lastPlayAt'))
        if (not at or not start < at <= end or observation['source'] != 'wahlap'
                or source_interval_delta(before, observation, account) != 1):
            continue
        counts['singlePlayIntervals'] += 1
        left, right = before['record'], observation['record']
        if (not left['high_score'] or not right['high_score'] or right['high_score'] <= left['high_score']):
            counts['nextScoreUnobserved'] += 1
            continue
        if right['high_score'] >= 760000:
            continue
        pairs = [(left[k], right[k]) for k in ('clear_cnt','full_combo_cnt','dondaful_combo_cnt')]
        if any(a is None or b is None or not 0 <= b-a <= 1 for a, b in pairs):
            continue
        label = int(any(b>a for a,b in pairs))
        _, song, _, level = cid.split(':')
        raw = catalog.get((int(song), int(level)))
        if not raw:
            continue
        family = identities.get(int(song), int(song))
        results.append((account, str(family), at.timestamp(), int(level), raw.get('star'), label))


def split_id(value, salt):
    return int(sha256((salt + value).encode()).hexdigest(), 16) % 5


def model_summary(rows):
    train_end = datetime.fromisoformat('2026-12-01T00:00:00+08:00').timestamp()
    test_start = datetime.fromisoformat('2026-12-04T00:00:00+08:00').timestamp()
    train, calibration, test = [], [], []
    for row in rows:
        account, family, when = row[:3]
        role = split_id(account, 'r3-clear-account/')
        group = split_id(family, 'r3-clear-family/')
        if when < train_end and role < 3 and group < 3:
            train.append(row)
        elif train_end <= when < test_start and role == group == 3:
            calibration.append(row)
        elif when >= test_start and role == group == 4:
            test.append(row)
    # Exploratory Laplace-smoothed course/stars estimate, restricted to past outcomes.
    # Observability is biased toward improved PB, so this cannot enable any exception.
    def assess(inputs):
        pred = []
        bins = defaultdict(list)
        for *_, level, star, outcome in inputs:
            matches = [r[-1] for r in train if r[3:5] == (level, star)]
            if not matches:
                continue
            p = (sum(matches)+1) / (len(matches)+2)
            pred.append((p, outcome))
            bins[min(9, int(10*p))].append((p, outcome))
        reliability = [dict(bin=k, n=len(v), predicted=sum(p for p,y in v)/len(v),
                             observed=sum(y for p,y in v)/len(v)) for k,v in sorted(bins.items())]
        brier = sum((p-y)**2 for p,y in pred)/len(pred) if pred else None
        ece = sum(r['n']*abs(r['predicted']-r['observed']) for r in reliability)/len(pred) if pred else None
        return dict(attempts=len(inputs), predictions=len(pred), reliability=reliability, brier=brier, ece=ece,
            thresholds={str(t):dict(n=sum(p>=t for p,y in pred), clears=sum(y for p,y in pred if p>=t))
                        for t in (.8,.9,.95)})
    return dict(eligibleImprovedLowScoreAttempts=len(rows), players=len({r[0] for r in rows}),
                observedClears=sum(r[-1] for r in rows), train=len(train), calibration=assess(calibration), holdout=assess(test),
                lowScoreExceptionsEnabled=False)


def main():
    parser = argparse.ArgumentParser()
    for key in ('pins','state','data','out'):
        parser.add_argument('--'+key, required=True, type=Path)
    args = parser.parse_args()
    catalog = metadata(args.data / 'songs')
    from taiko_bot.runtime.player.center.recommendation_support.taiko_domain_adapter import identity_inputs
    families, _ = identity_inputs(args.data / 'songs/song_data.json')
    groups, counts, data, ablation = defaultdict(Counter), Counter(), [], defaultdict(Counter)
    score_summary = defaultdict(Counter)
    for filename, bid in sorted(json.loads(args.pins.read_bytes()).items()):
        account = base64.urlsafe_b64decode(Path(filename).stem[7:]+'===').decode()
        home = args.data / 'userdata/.taiko-publications' / account
        with closing(sqlite3.connect((args.state / filename).as_uri()+'?mode=ro', uri=True)) as db:
            db.execute('pragma query_only=on')
            snap, fp, material, baseline = db.execute('select snapshot,fingerprint,material,baseline from batches where id=?',(bid,)).fetchone()
        pair = image(home, account, snap)
        if pair is None:
            continue
        manifest, current = pair
        assert digest(current) == fp
        counts['matchedPlayers'] += 1
        pool = json.loads(material)['candidatePool']
        score_probe(pool,current.get('songs',()),(current.get('_meta') or {}).get('source'),catalog,score_summary)
        df_probe(pool, json.loads(baseline), current, args.data/'songs', catalog, groups, ablation)
        for _ in range(8):
            parent = manifest.get('previousCommitId')
            if not parent:
                break
            pair = image(home, account, parent)
            if pair is None:
                break
            earlier, previous = pair
            start, end = (datetime.fromtimestamp(m['fileMtimes']['current'], timezone.utc) for m in (earlier,manifest))
            labels(account, previous, current, start, end, counts, data, catalog, families)
            manifest, current = earlier, previous
    args.out.write_text(json.dumps(dict(evidence=counts, df=groups, pb=score_summary, crownAblation=ablation, clear=model_summary(data)),
                                   ensure_ascii=False, indent=2)+'\n')


if __name__ == '__main__':
    main()
