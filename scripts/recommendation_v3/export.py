"""Private Agent input stream. Send stdout only through a private transfer."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import hmac
import json
import secrets
import sys

from sakura_taiko_core.rating.v2 import compute_dim_topN_means_v2
from taiko_bot.recommendation_v3.catalog import PROFILE, load, token
from taiko_bot.recommendation_v3.facts import observations
from taiko_bot.recommendation_v3.personal import style_for
from taiko_bot.recommendation_v3.rating import Rating
from .history import accounts, stream


def group(cat, uid, snapshots):
    at, rows, _ = snapshots[-1]
    r = Rating(rows, cat.songs, cat.defaults, PROFILE, cat.refs)
    if len(r.results) < 20:
        return []
    axes = compute_dim_topN_means_v2(r.results, full_score_refs=cat.refs)
    scores = {token(k): int(v['high_score']) for k, v in observations(rows, cat).items()
              if v and (int(v['song_no']), k[1]) in cat.charts and v.get('highscore_datetime')}
    if not scores:
        return []
    return [dict(account=uid, at=at, rating=r.baseline, style=style_for(axes, cat.refs, len(r.results)),
                 scores=scores)]


def export(root, cat, cutoff, cohort, build, fold):
    secret = secrets.token_bytes(32)

    def collect(folder):
        try:
            uid = hmac.digest(secret, folder.name.encode(), 'sha256').hex()
            series = list(stream(folder, cat.aliases, cutoff))
            if not series:
                return 'missing', []
            rows = build(cat, uid, series)
            return 'used' if rows else 'insufficient', rows
        except (OSError, UnicodeError, json.JSONDecodeError):
            return 'unreadable', []

    stats = Counter()
    accepted = []
    with ThreadPoolExecutor(8) as pool:
        for status, rows in pool.map(collect, accounts(root, fold if cohort else 1 - fold)):
            stats[status] += 1
            accepted.extend(rows)
    print(cat.revision, stats, len(accepted), file=sys.stderr)
    data = dict(version='v3-input/1', source='wahlap', catalogHash=cat.revision, cutoff=cutoff)
    data['referenceFold'] = fold
    if not cohort:
        data['cohortHash'] = build.cohort_hash
    data['players' if cohort else 'observations'] = accepted
    json.dump(data, sys.stdout, allow_nan=False)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root')
    parser.add_argument('cutoff', type=int)
    parser.add_argument('--structure')
    parser.add_argument('--cohort')
    parser.add_argument('--reference-fold', type=int, choices=[0, 1], default=1)
    args = parser.parse_args()
    cat = load(args.root + '/songs', args.structure)
    build = group
    if args.cohort:
        from .labels import calibration
        build = calibration(cat, args.cohort, args.reference_fold)
    export(args.root, cat, args.cutoff, not args.cohort, build, args.reference_fold)
