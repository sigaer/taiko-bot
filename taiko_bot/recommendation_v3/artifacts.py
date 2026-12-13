"""Content-addressed Agent contract. A digest supplied out of band pins pilot approval."""
from dataclasses import dataclass
from hashlib import sha256
from math import floor
from pathlib import Path
import re

from sakura_taiko_core.rating.v2 import V2_DIM_COLUMNS
from taiko_bot.recommendation_pilot.cohort import decode_json, _number, _count
from .catalog import PROFILE, token


def require(condition):
    if not condition:
        raise ValueError('unusable recommendation evidence')


def cohort_member(account):
    return sha256(('v3-split:' + str(account)).encode()).digest()[0] < 128


def read_model(path, revision, at, *, expected=None):
    raw = Path(path).read_bytes()
    fingerprint = sha256(raw).hexdigest()
    require(expected is None or fingerprint == expected)
    data = decode_json(raw)
    require(data['version'] == 'v3-model/1' and data['source'] == 'wahlap'
            and data['producer'] == 'taiko-agent/recommendation-v3/1'
            and data['ratingBasis'] == PROFILE and data['catalogHash'] == revision
            and data['ratingBinWidth'] == .5 and data['medianConfidence'] == .95
            and re.fullmatch('[0-9a-f]{64}', data['inputHash'])
            and 0 < _count(data['cutoff']) <= at)
    accounts = _count(data['accounts'])
    if accounts:
        first, last = data['observedRange']
        require(0 < _count(first) <= _count(last) < data['cutoff'])
    for key, groups in data['cohorts'].items():
        require(re.fullmatch('[1-9][0-9]*:[45]', key))
        seen = set()
        for row in groups:
            center, style = _number(row['rating'], 0, 15.5), row['style']
            require(row['radius'] in (0, .5, 1) and (center, style) not in seen and center * 2 == int(center * 2)
                    and style in ['均衡', *V2_DIM_COLUMNS])
            seen.add((center, style))
            require(10 <= _count(row['n']) <= _count(row['groupAccounts']) <= accounts
                    and _number(row['coverage'], 0, 1) == row['n'] / row['groupAccounts'])
            q = [_count(row[f'p{i}']) for i in (10, 25, 50, 75, 90)]
            lo, hi = row['ci']
            require(q == sorted(q) and 0 < q[0] <= q[-1] <= 2_000_000
                    and 0 < _count(lo) <= q[2] <= _count(hi) <= 2_000_000)
    for mode in ('new', 'played', 'mature'):
        edge, p = -2_000_000, 0.
        for row in data['calibration'][mode]:
            require(type(row['low']) is int and type(row['high']) is int
                    and edge <= row['low'] < row['high'] <= 2_000_001
                    and p <= _number(row['p'], 0, 1)
                    and 10 <= _count(row['accounts']) <= accounts
                    and _count(row['n']) >= max(30, row['accounts']))
            edge, p = row['high'], row['p']
    return data, fingerprint


@dataclass(frozen=True)
class Models:
    cohorts: dict
    calibration: dict
    hashes: dict
    cutoff: int
    reference_fold: int = 1

    def match(self, family, rating, style):
        center = floor(rating * 2 + .5) / 2
        for row in self.cohorts.get(token(family), []):
            if (row['rating'] == center and row['style'] == style and row['coverage'] >= .1
                    and row['ci'][1] - row['ci'][0] <= 150000):
                return row
        return None

    def probability(self, mode, margin):
        return next((r for r in self.calibration.get(mode, []) if r['low'] <= margin < r['high']), None)


def load_pair(directory, catalog, at, *, approval=None):
    """Offline QA can evaluate unapproved files. Bot supplies a mandatory trusted pin."""
    root = Path(directory)
    manifest = (root / 'manifest.json').read_bytes()
    if approval is not None:
        require(approval == sha256(manifest).hexdigest())
    spec = decode_json(manifest)
    require(spec['version'] == 'v3-manifest/1' and spec['catalogHash'] == catalog.revision
            and spec['split'] == 'v3-split' and at < _count(spec['expires']))
    group, g = read_model(root / 'group.json', catalog.revision, at, expected=spec['group'])
    cal, c = read_model(root / 'calibration.json', catalog.revision, at, expected=spec['calibration'])
    require(cal['cohortHash'] == g and cal['referenceFold'] == group['referenceFold']
            and group['referenceFold'] in (0, 1) and group['cutoff'] < cal['cutoff'] and not cal['cohorts']
            and not any(group['calibration'].values()) and group['accounts'] > 0
            and cal['observedRange'] and cal['observedRange'][0] >= group['cutoff'])
    return Models(group['cohorts'], cal['calibration'], dict(group=g, calibration=c), cal['cutoff'], group['referenceFold'])
