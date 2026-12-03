"""Strict aggregate-only boundary. No player records or guessed chart identities."""
from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import re

RATING_DEFINITION = "bot-center-core-0.1.1:AI_rating:top20:preserve:v1"
SCORE_DEFINITION = "hiroba:chart-personal-best:points:v1"
_TOKEN = re.compile(r"^[A-Za-z0-9._:/-]{1,160}$")


def _fields(value, names):
    if not isinstance(value, dict) or set(value) != set(names.split()):
        raise ValueError("Unexpected aggregate schema fields")


def _token(value):
    if not isinstance(value, str) or not _TOKEN.fullmatch(value):
        raise ValueError("Invalid aggregate identifier")
    return value


def _number(value, low=0, high=math.inf):
    if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
        raise ValueError("Invalid aggregate number")
    return value


def _count(value):
    if type(value) is not int or value < 0:
        raise ValueError("Invalid aggregate count")
    return value


@dataclass(frozen=True)
class Evidence:
    canonical_chart_id: str
    rating_definition: str
    low: float
    high: float
    distinct_player_count: int
    effective_sample_size: float
    q25: float
    q50: float
    q75: float
    median_ci: tuple[float, float]
    observed: tuple[int, int, int, int]  # denominator, clear, FC, DF; distinct players
    coverage: float
    model_version: str
    snapshot_revision: str

    @property
    def reliable(self):
        # Provisional conservative gates; calibration awaits real held-out evidence.
        return (self.distinct_player_count >= 30 and self.effective_sample_size >= 20
                and self.coverage >= .5 and self.median_ci[1] - self.median_ci[0] <= 100000
                and self.q75 - self.q25 <= 200000)

    def reference(self):
        return dict(canonicalChartId=self.canonical_chart_id,
                    scoreQ25=self.q25, scoreQ50=self.q50, scoreQ75=self.q75,
                    medianCI=list(self.median_ci), distinctPlayerCount=self.distinct_player_count,
                    effectiveSampleSize=self.effective_sample_size, coverage=self.coverage,
                    observed=dict(zip(('denominator', 'clear', 'fc', 'df'), self.observed)),
                    ratingDefinition=self.rating_definition,
                    ratingPosition=dict(low=self.low, high=self.high),
                    modelVersion=self.model_version, snapshotRevision=self.snapshot_revision)


@dataclass(frozen=True)
class CohortArtifact:
    catalog_revision: str
    score_definition: str
    identities: tuple[tuple[int, int, str], ...]
    rows: tuple[Evidence, ...]

    def canonical(self, song_id, level):
        # Exactly one source and one canonical mapping, even across aliases.
        hits = [c for s, l, c in self.identities if (s, l) == (song_id, level)]
        if len(hits) != 1 or sum(c == hits[0] for _, _, c in self.identities) != 1:
            return None
        return hits[0]

    def lookup(self, canonical_chart_id, rating_definition, rating_position, *,
               catalog_revision, score_definition=SCORE_DEFINITION):
        if (catalog_revision != self.catalog_revision or score_definition != self.score_definition
                or type(rating_position) not in (int, float) or not math.isfinite(rating_position)):
            return None
        hits = [r for r in self.rows if r.canonical_chart_id == canonical_chart_id
                and r.rating_definition == rating_definition and r.low <= rating_position < r.high]
        return hits[0] if len(hits) == 1 and hits[0].reliable else None


def parse_artifact(data):
    _fields(data, 'schemaVersion catalogRevision scoreDefinition identities rows')
    if data['schemaVersion'] != 'bot-cohort-v1':
        raise ValueError('Unsupported cohort schema')
    if not isinstance(data['rows'], list) or not isinstance(data['identities'], list):
        raise ValueError('Aggregate arrays required')
    if len(data['rows']) > 100000 or len(data['identities']) > 50000:
        raise ValueError('Aggregate size limit')
    identities = []
    for entry in data['identities']:
        _fields(entry, 'songId level canonicalChartId')
        if _count(entry['songId']) == 0 or type(entry['level']) is not int or entry['level'] not in range(1, 6):
            raise ValueError('Invalid chart identity')
        identities.append((entry['songId'], entry['level'], _token(entry['canonicalChartId'])))
    rows = []
    for row in data['rows']:
        _fields(row, 'canonicalChartId ratingDefinition ratingPosition distinctPlayerCount effectiveSampleSize scoreQ25 scoreQ50 scoreQ75 medianCI observed coverage modelVersion snapshotRevision')
        _fields(row['ratingPosition'], 'low high')
        _fields(row['observed'], 'denominator clear fc df')
        n = _count(row['distinctPlayerCount'])
        ess = _number(row['effectiveSampleSize'], 0, n)
        low, high = (_number(row['ratingPosition'][k]) for k in ('low', 'high'))
        qs = [_number(row[k]) for k in ('scoreQ25', 'scoreQ50', 'scoreQ75')]
        ci = row['medianCI']
        if not isinstance(ci, list) or len(ci) != 2:
            raise ValueError('Median confidence interval required')
        ci = tuple(_number(x) for x in ci)
        obs = tuple(_count(row['observed'][k]) for k in ('denominator', 'clear', 'fc', 'df'))
        if not (low < high and qs == sorted(qs) and ci[0] <= qs[1] <= ci[1]
                and n >= obs[0] >= obs[1] >= obs[2] >= obs[3]):
            raise ValueError('Inconsistent aggregate')
        rows.append(Evidence(_token(row['canonicalChartId']), _token(row['ratingDefinition']),
                             low, high, n, ess, *qs, ci, obs, _number(row['coverage'], 0, 1),
                             _token(row['modelVersion']), _token(row['snapshotRevision'])))
    return CohortArtifact(_token(data['catalogRevision']), _token(data['scoreDefinition']),
                          tuple(identities), tuple(rows))


def load_artifact(path):
    # One bounded read, including special files. No producer code execution.
    with Path(path).open('rb') as source:
        raw = source.read(16 * 1024 * 1024 + 1)
    if len(raw) > 16 * 1024 * 1024:
        raise ValueError('Aggregate file too large')
    if raw.startswith(b'PK\x03\x04'):
        from .agent_cohort import load_agent_package
        import zipfile
        try:
            return load_agent_package(raw)
        except (zipfile.BadZipFile, RuntimeError, NotImplementedError):
            raise ValueError('Invalid or unsupported Agent ZIP') from None
    data = decode_json(raw)
    if isinstance(data, dict) and data.get('schemaVersion') == 'r5.1.3/cohort-v1':
        from .agent_cohort import parse_agent_artifact
        return parse_agent_artifact(data, sha256=hashlib.sha256(raw).hexdigest())
    return parse_artifact(data)


def decode_json(raw):
    """Shared strict JSON decoder for aggregate formats; reject duplicate fields everywhere."""
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError('Duplicate JSON field')
            result[key] = value
        return result
    return json.loads(raw, object_pairs_hook=unique)


def catalog_revision(paths):
    """Hash the actual public inputs, including availability and target definitions."""
    digest = hashlib.sha256()
    for name, path in sorted(paths.items()):
        digest.update(name.encode() + b'\0')
        digest.update(hashlib.sha256(Path(path).read_bytes()).digest())
    return 'sha256:' + digest.hexdigest()
