"""Checksum-verified R5.1.3 intake with chart-local quarantine.

Package integrity and shared score semantics remain global properties. A chart
with malformed statistics cannot suppress other valid logical chart records.
"""
from dataclasses import dataclass, replace
import hashlib
import io
import zipfile

from .agent_cohort import AgentSnapshot, _fields, _hash, parse_agent_artifact
from .cohort import decode_json
from .cohort_query_r14 import NativeSemantics, SOURCE_REFS, snapshot_fingerprint

VERSION = 'bot-r1.5-agent-intake/1'
REVIEWED_SOURCE_MANIFEST = '0b5e9d79bf2b9b61fa14ed604fb69d673787d7e420b64648b24c557d0eec6588'


@dataclass(frozen=True)
class AgentIntake:
    snapshot: AgentSnapshot
    semantics: NativeSemantics | None
    report: dict


def _verified_contents(raw):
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
        return contents['cohort-v1.json']


def load_agent_package_r15(raw):
    """Return parsed snapshot, content-bound semantics and quarantine diagnostics.

    Reuse the reviewed strict metadata parser and chart parser independently.
    The original aggregate SHA stays unchanged after quarantine; the semantics
    additionally bind the filtered parsed content. The known source manifest
    identifies the previously reviewed export family, not revision equivalence
    with the current Bot catalog.
    """
    aggregate = _verified_contents(raw)
    data = decode_json(aggregate)
    if not isinstance(data, dict) or not isinstance(data.get('charts'), dict) or len(data['charts']) > 50000:
        raise ValueError('Invalid Agent chart aggregate')
    source_sha = hashlib.sha256(aggregate).hexdigest()
    metadata = dict(data, charts={})
    base = parse_agent_artifact(metadata, sha256=source_sha, package_hashes_verified=True)
    charts, rejected = [], []
    for key, row in data['charts'].items():
        try:
            parsed = parse_agent_artifact(dict(metadata, charts={key: row}),
                sha256=source_sha, package_hashes_verified=True)
            chart = parsed.charts[0]
            # The old parser admits ESS == 0; no observed weighted distribution
            # can be used without positive effective sample size.
            if chart.effective_sample_size <= 0:
                raise ValueError('Empty effective sample')
            charts.append(chart)
        except (ValueError, TypeError, KeyError, OverflowError) as error:
            rejected.append(dict(agentChartKey=key, reason=str(error)))
    snapshot = replace(base, charts=tuple(charts))
    content_sha = snapshot_fingerprint(snapshot)
    semantics = (NativeSemantics(source_sha, content_sha, snapshot.source_manifest, SOURCE_REFS)
                 if snapshot.source_manifest == REVIEWED_SOURCE_MANIFEST else None)
    return AgentIntake(snapshot, semantics, dict(version=VERSION,
        inputChartCount=len(data['charts']), validChartCount=len(charts),
        quarantinedChartCount=len(rejected), quarantinedCharts=rejected,
        artifactSha256=source_sha, filteredContentSha256=content_sha,
        packageHashesVerified=True, sourceSemanticsReviewed=semantics is not None,
        sourceManifest=snapshot.source_manifest))
