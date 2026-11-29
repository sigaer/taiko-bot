"""Native R5.1.3 aggregate intake; unsupported semantics remain explicit unknowns.

This package is a single rating-centered kernel snapshot, not an interval model.
Until its missing contracts are supplied it is inspectable but cannot calibrate M0.
"""
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
import hashlib
import io
import re
import zipfile

from .cohort import _count, _fields, _number, decode_json

SCHEMA_VERSION = 'r5.1.3/cohort-v1'
BLOCKERS = (
    'chart_identity_revision_mapping_unverified',
    'rating_formula_duplicate_policy_and_kernel_support_unverified',
    'score_observation_definition_unverified',
    'catalog_source_manifest_equivalence_unverified',
    'median_confidence_interval_missing',
    'matched_pool_coverage_missing',
    'clear_fc_df_observations_missing',
    'asof_timezone_unspecified',
)
_HASH = re.compile(r'^[0-9a-f]{64}$')
_CHART = re.compile(r'^[1-9][0-9]{0,9}:[1-5]$')
_GROUP = re.compile(r'^[1-5]:(?:[1-9]|10)$')


def _hash(value):
    if not isinstance(value, str) or not _HASH.fullmatch(value):
        raise ValueError('Invalid producer digest')
    return value


def _date(value):
    if not isinstance(value, str) or len(value) > 40:
        raise ValueError('Invalid producer timestamp')
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        raise ValueError('Invalid producer timestamp') from None


def _range(value):
    if not isinstance(value, list) or len(value) != 2:
        raise ValueError('Invalid producer observation range')
    try:
        if _date(value[0]) > _date(value[1]):
            raise ValueError('Reversed producer observation range')
    except TypeError:
        raise ValueError('Inconsistent timestamp timezone') from None
    return tuple(value)


@dataclass(frozen=True)
class AgentChart:
    song_id: int
    level: int
    chart_identity: str
    chart_revision: str
    distinct_player_count: int
    effective_sample_size: float
    q25: int
    q50: int
    q75: int


@dataclass(frozen=True)
class AgentSnapshot:
    scope: str
    as_of: str
    units: str
    rating_match: str
    observation_range: tuple[str, str]
    bandwidth: float
    snapshot: str
    rating_center: float
    source_manifest: str
    broad_accounts: int
    broad_dates: tuple[str, str]
    broad_groups: tuple[tuple[str, int, tuple[float, float, float]], ...]
    charts: tuple[AgentChart, ...]
    sha256: str = ''
    package_hashes_verified: bool = False

    def canonical(self, song_id, level):
        # songId:course and an opaque hash are not proof of equivalence to Bot's chart.
        return None

    def lookup(self, *args, **kwargs):
        # Do not invent CI, coverage, crown counts, intervals or formula equivalence.
        return None

    @property
    def blockers(self):
        return tuple(b for b in BLOCKERS if b != 'asof_timezone_unspecified' or _date(self.as_of).tzinfo is None)

    def diagnostics(self):
        counts = Counter()
        for row in self.charts:
            counts['distinctPlayersAtLeast30'] += row.distinct_player_count >= 30
            counts['effectiveSampleSizeAtLeast20'] += row.effective_sample_size >= 20
            counts['bothSampleGates'] += row.distinct_player_count >= 30 and row.effective_sample_size >= 20
            counts['iqrWithinPilotLimit'] += row.q75 - row.q25 <= 200000
            counts['chartPlayersExceedBroadAccounts'] += row.distinct_player_count > self.broad_accounts
        return dict(schemaVersion=SCHEMA_VERSION, scope=self.scope, asOf=self.as_of,
                    chartCount=len(self.charts), broadGroupCount=len(self.broad_groups),
                    ratingMatchKind='single-center-kernel-snapshot', bandwidth=self.bandwidth,
                    # The exact personal-centered rating value stays in the private input.
                    snapshotRevision=self.snapshot, sourceManifest=self.source_manifest,
                    artifactSha256=self.sha256, packageHashesVerified=self.package_hashes_verified,
                    sampleGates=dict(counts), calibrationEligibleCharts=0,
                    blockers=list(self.blockers), effectiveModel='M0')


def parse_agent_artifact(data, *, sha256='', package_hashes_verified=False):
    _fields(data, 'schemaVersion scope asOf units ratingMatch range bandwidth snapshot rating sourceManifest broad charts')
    if (data['schemaVersion'] != SCHEMA_VERSION or data['scope'] != 'CN-frozen-R3-ruleset'
            or data['units'] != '同谱为国行总分；宽组为扣滚奏击打率'
            or data['ratingMatch'] != 'V1 AI Top20 核相近玩家'):
        raise ValueError('Unsupported Agent aggregate definition')
    as_of = _date(data['asOf'])
    dates = _range(data['range'])
    try:
        if _date(dates[1]) > as_of:
            raise ValueError('Observations after snapshot')
    except TypeError:
        raise ValueError('Inconsistent snapshot timezone') from None
    bandwidth = _number(data['bandwidth'])
    if bandwidth <= 0:
        raise ValueError('Kernel bandwidth must be positive')
    center = _number(data['rating'])
    snapshot, source = _hash(data['snapshot']), _hash(data['sourceManifest'])
    broad = data['broad']
    _fields(broad, 'nAccounts dates groups')
    accounts = _count(broad['nAccounts'])
    broad_dates = _range(broad['dates'])
    try:
        if _date(broad_dates[0]) < _date(dates[0]) or _date(broad_dates[1]) > _date(dates[1]):
            raise ValueError('Broad observations outside snapshot range')
    except TypeError:
        raise ValueError('Inconsistent broad timestamp timezone') from None
    if not isinstance(broad['groups'], dict) or len(broad['groups']) > 50:
        raise ValueError('Invalid broad aggregate groups')
    groups = []
    for key, row in broad['groups'].items():
        if not _GROUP.fullmatch(key):
            raise ValueError('Invalid course/star group')
        _fields(row, 'n precision')
        n = _count(row['n'])
        qs = row['precision']
        if not isinstance(qs, list) or len(qs) != 3 or not 5 <= n <= accounts:
            raise ValueError('Invalid broad population/quantiles')
        qs = tuple(_number(v, 0, 1) for v in qs)
        if list(qs) != sorted(qs):
            raise ValueError('Unordered broad quantiles')
        groups.append((key, n, qs))
    if not isinstance(data['charts'], dict) or len(data['charts']) > 50000:
        raise ValueError('Invalid Agent chart aggregate')
    charts, identities = [], set()
    for key, row in data['charts'].items():
        if not _CHART.fullmatch(key):
            raise ValueError('Invalid Agent chart key')
        _fields(row, 'chartIdentity chartRevision n effective_sample_size q25_score median_score q75_score')
        identity, revision = _hash(row['chartIdentity']), _hash(row['chartRevision'])
        if identity in identities:
            raise ValueError('Ambiguous Agent chart identity')
        identities.add(identity)
        n = _count(row['n'])
        if n < 1:
            raise ValueError('Empty chart aggregate')
        ess = _number(row['effective_sample_size'], 0, n)
        qs = tuple(_count(row[k]) for k in ('q25_score', 'median_score', 'q75_score'))
        if list(qs) != sorted(qs):
            raise ValueError('Unordered chart quantiles')
        song_id, level = map(int, key.split(':'))
        charts.append(AgentChart(song_id, level, identity, revision, n, ess, *qs))
    return AgentSnapshot(data['scope'], data['asOf'], data['units'], data['ratingMatch'],
                         dates, bandwidth, snapshot, center, source, accounts, broad_dates,
                         tuple(groups), tuple(charts), sha256, package_hashes_verified)


def load_agent_package(raw):
    """Verify a bounded four-file ZIP in memory; never extract or execute its contents."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(raw))
    except zipfile.BadZipFile:
        raise ValueError('Invalid Agent ZIP') from None
    with archive:
        entries = archive.infolist()
        if len(entries) != 4 or sum(e.file_size for e in entries) > 16 * 1024 * 1024:
            raise ValueError('Unexpected Agent ZIP size/members')
        names = [e.filename for e in entries]
        if len(names) != len(set(names)) or any('/' in n or '\\' in n or n in ('.', '..') for n in names):
            raise ValueError('Invalid Agent ZIP paths')
        docs = [n for n in names if n.endswith('.md')]
        required = {'cohort-v1.json', 'cohort.schema.json', 'SHA256.json'}
        if len(docs) != 1 or set(names) != required | set(docs):
            raise ValueError('Unexpected Agent ZIP contents')
        # Some producer archives omit UTF-8 filename flags; match the single document by hash.
        contents = {n: archive.read(n) for n in names}
        hashes = decode_json(contents['SHA256.json'])
        _fields(hashes, 'cohort-v1.json cohort.schema.json 读取说明.md')
        for actual, expected in [('cohort-v1.json', 'cohort-v1.json'),
                                 ('cohort.schema.json', 'cohort.schema.json'), (docs[0], '读取说明.md')]:
            if hashlib.sha256(contents[actual]).hexdigest() != _hash(hashes[expected]):
                raise ValueError('Agent package checksum mismatch')
        schema = decode_json(contents['cohort.schema.json'])
        if not isinstance(schema, dict) or schema.get('$id') != 'urn:taiko-agent:r5.1.3:cohort:v1':
            raise ValueError('Unexpected producer schema identifier')
        return parse_agent_artifact(decode_json(contents['cohort-v1.json']),
                                    sha256=hashlib.sha256(contents['cohort-v1.json']).hexdigest(),
                                    package_hashes_verified=True)
