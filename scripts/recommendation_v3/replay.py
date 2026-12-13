"""Temporal replay across every eligible Publication in the non-cohort fold."""
import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
import json
from pathlib import Path
import sys

from sakura_taiko_core.score.v2 import result_from_entry
from sakura_taiko_core.rating.v2 import aggregate_topN_value_v2
from taiko_bot.recommendation_v3.artifacts import load_pair
from taiko_bot.recommendation_v3.catalog import PROFILE, load, token
from taiko_bot.recommendation_v3.facts import observations, outcome
from taiko_bot.recommendation_v3.shadow import compare
from .history import accounts, stream
from .labels import windows


def assess(session, pool, baseline, candidate, after, start, end):
    cat = session.cat
    later = observations(after, cat)
    measures, labels = Counter(), []
    by_family = {r['family']: r for r in pool}
    for family, row in later.items():
        rec = by_family.get(token(family))
        actual = outcome(session.seen.get(family), row, start, end)
        if not rec or actual is None:
            continue
        measures['verifiedIntervals'] += 1
        measures['absoluteError'] += abs(rec['prediction']['predictedScore'] - actual)
        for target in rec['targets']:
            if target['probability'] is None:
                measures['unsupported'] += 1
            else:
                labels.append(dict(at=end, predictedAt=start, mode=rec['mode'],
                                   hit=actual >= target['score'], p=target['probability']))

    # Independent replay of the full list, including each prefix and every
    # primary score's single substitution. Do not use the Top21 shortcut here.
    def verify_full(replacements, expected):
        results = [r for r in session.rating.results
                   if cat.family((r.song_id, r.level)) not in replacements]
        results.extend(replacements.values())
        value = aggregate_topN_value_v2(results, 'AI_rating', 20, full_score_refs=cat.refs)
        if abs(value - expected) > 1e-10:
            raise ValueError('Core counterfactual mismatch')
        measures['verifiedRatings'] += 1

    for arm, rows in [('v2', baseline), ('v3', candidate)]:
        stats = Counter()
        joint, realized, replaced = [], [], {}
        for row in rows:
            key = row['key'] if arm == 'v3' else (row['song_id'], row['level'])
            family = cat.family(key)
            stats['rows'] += 1
            stats['inB20'] += family in session.rating.top
            rec = by_family.get(token(family))
            if rec:
                pred = rec['prediction']
                stats['axisMeasured'] += 1
                stats['demandWithinProfile'] += min(pred['gaps'].values()) >= 0
            if arm == 'v3':
                main = row['main']
                goal = main['scenario']
                projected = result_from_entry(dict(song_no=key[0], level=key[1],
                    good_cnt=goal['good'], ok_cnt=goal['ok'], ng_cnt=goal['miss'],
                    high_score=goal['score']), cat.songs, profile=PROFILE)
                verify_full({family: projected}, main['rating']['targetRating'])
                replaced[family] = projected
                verify_full(replaced, row['marginal']['targetRating'])
                stats['new'] += row['mode'] == 'new'
                stats['matched'] += row['cohort'] is not None
                if main['probability'] is not None:
                    stats['supported'] += 1
                    stats['p'] += main['probability']
                    stats['expectedMarginal'] += main['probability'] * row['marginal']['gain']
            else:
                goal = dict(accuracy=row['target_accuracy'], badRate=row['target_bad_rate'])
            change = session.rating.simulate(key, goal, joint)
            joint.append((key, goal))
            stats['jointGain'] += change['gain']
            previous, observed = session.seen.get(family), later.get(family)
            if family in session.seen and not previous:
                continue
            actual = outcome(previous, observed, start, end)
            if actual is None:
                continue
            stats['attempted'] += 1
            result = result_from_entry(observed, cat.songs, profile=PROFILE)
            if arm == 'v3':
                stats['hits'] += actual >= main['score']
                if main['probability'] is not None:
                    stats['supportedAttempts'] += 1
                    stats['predictedHits'] += main['probability']
                    labels.append(dict(at=end, predictedAt=start, mode=row['mode'],
                                       hit=actual >= main['score'], p=main['probability'], selected=True))
            else:
                stats['hits'] += bool(result and result.accuracy >= goal['accuracy'])
            if result:
                play = dict(accuracy=result.accuracy, badRate=result.bad_rate)
                actual_key = result.song_id, result.level
                gain = session.rating.simulate(actual_key, play, realized)['gain']
                stats['observedGain'] += gain
                realized.append((actual_key, play))
        measures.update({arm + '.' + name: value for name, value in stats.items()})
    return measures, labels


def replay(directory):
    series = list(stream(directory, CAT.aliases, END))
    summary, labels = Counter(), []
    sample = None
    for start, end, before, after, history in windows(series, MODELS.cutoff):
        def capture(*args):
            measures, tests = assess(*args, after, start, end)
            summary.update(measures)
            labels.extend(tests)

        pair = compare(CAT, before, MODELS, start, history=history, observe=capture)
        summary.update(pair['diagnostic'])
        summary['snapshots'] += 1
        if pair['candidate'] and sample is None:
            sample = pair
    return summary, labels, sample


def run(args):
    global CAT, MODELS, END
    CAT = load(args.root / 'songs', args.structure)
    END = args.end
    MODELS = load_pair(args.model, CAT, END)
    summary, labels = Counter(), []
    folders = list(accounts(args.root, 1 - MODELS.reference_fold))
    import multiprocessing
    with ProcessPoolExecutor(args.jobs, mp_context=multiprocessing.get_context('fork')) as pool:
        for totals, tests, sample in pool.map(replay, folders):
            summary.update(totals)
            summary['players'] += bool(totals)
            summary['playersWithLabels'] += bool(tests)
            labels.extend(tests)
            if sample and args.review and not args.review.exists():
                with args.review.open('x') as file:
                    json.dump(sample, file, ensure_ascii=False, allow_nan=False)
    report = dict(catalogHash=CAT.revision, models=MODELS.hashes, inspected=len(folders),
                  cutoff=MODELS.cutoff, end=END, acceptance=None, summary=summary)
    args.report.write_text(json.dumps(report, indent=2, sort_keys=True))
    print(summary, file=sys.stderr)
    selected = [r for r in labels if r.get('selected')]
    with args.report.with_suffix('.selected.json').open('w') as out:
        json.dump(dict(cutoff=MODELS.cutoff, observations=selected), out)
    json.dump(dict(cutoff=MODELS.cutoff, observations=[r for r in labels if not r.get('selected')]), sys.stdout)


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('root', type=Path)
    cli.add_argument('model', type=Path)
    cli.add_argument('end', type=int)
    cli.add_argument('report', type=Path)
    cli.add_argument('--jobs', type=int, default=4)
    cli.add_argument('--review', type=Path)
    cli.add_argument('--structure')
    run(cli.parse_args())
