"""Per-chart R5.1.3 identity verification against an explicit Bot catalog.

No discovery I/O or fuzzy names. The caller supplies only manifest-selected TJA
bytes (or an existing source hash for producer ledger-only identities). The
producer's conservative full-source revision is reproduced, never replaced by a
song/course label. Audio and offsets are outside that revision by design.
"""
from collections import Counter
from hashlib import sha256
import json
import re
from itertools import combinations

VERSION = 'bot-r1.4-chart-mapping/1'
AGENT_SOURCE_REVISION = '1581c0fec9cdb995fc7fa31579897667b15bcc78'
IDENTITY_SOURCE = ('https://github.com/sigaer/taiko-agent/blob/' + AGENT_SOURCE_REVISION +
                   '/experiments/r4.1-full-population-recommendation/identity41.py')
# R2.1 identity.py explicitly records these enum names, including Ura, not Edit.
AGENT_COURSES = {3: 'Hard', 4: 'Oni', 5: 'Ura'}
BOT_COURSES = {1: 'Easy', 2: 'Normal', 3: 'Hard', 4: 'Oni', 5: 'Edit'}
RULESET = 'CN-frozen-R3-ruleset'
SCORING_FIELDS = ('initial_points', 'ok_points', 'tenjo_score', 'max_combo')
IGNORED_METADATA = frozenset(('TITLE', 'SUBTITLE', 'TITLEJA', 'TITLEEN', 'TITLECN',
    'TITLETW', 'TITLEKO', 'ARTIST', 'GENRE', 'WAVE', 'SONGID', 'ID', 'DEMOSTART',
    'OFFSET', 'MOVIEOFFSET'))
_HASH = re.compile(r'^[0-9a-fA-F]{64}$')
TRANSLATION_METADATA = ('TITLEZH', 'TITLEZH_TW', 'SUBTITLEJA', 'SUBTITLEZH', 'SUBTITLEZH_TW')


def _digest(value):
    # This producer digest deliberately does NOT sort dictionary keys.
    return sha256(json.dumps(value, ensure_ascii=False, separators=(',', ':'),
                             allow_nan=False).encode()).hexdigest()


def source_revision(raw, course, *, omit_translation=()):
    """Reproduce identity41.identities. Do not strip comments/unknown directives."""
    if not isinstance(raw, bytes) or not 0 < len(raw) <= 2 * 1024 * 1024:
        raise ValueError('Bounded TJA bytes required')
    if course not in AGENT_COURSES:
        raise ValueError('Producer course enum unavailable')
    if not set(omit_translation) <= set(TRANSLATION_METADATA):
        raise ValueError('Only non-gameplay translation metadata may be projected')
    for encoding in ('utf-8-sig', 'cp932', 'gb18030'):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise ValueError('Unsupported source encoding')
    structural = []
    in_chart = False
    for line in text.splitlines():
        line = line.strip()
        if line.upper().split(' ', 1)[0] == '#START':
            in_chart = True
        excluded = IGNORED_METADATA | (set(omit_translation) if not in_chart else set())
        if line and line.split(':', 1)[0].upper() not in excluded:
            structural.append(line)
        if line.upper() == '#END':
            in_chart = False
    return _digest([AGENT_COURSES[course], course, structural])


def matching_source_revision(raw, course, expected):
    """Exact hash test across at most 32 known translation-only projections.

    Current ESE added translation metadata in 2026. Those fields affect neither
    notes nor timeline, but identity41 retained them. Never strip comments,
    scoring directives, unknown commands, course boundaries or note data.
    """
    for count in range(len(TRANSLATION_METADATA) + 1):
        for omitted in combinations(TRANSLATION_METADATA, count):
            if source_revision(raw, course, omit_translation=omitted) == expected:
                return list(omitted)
    return None


def matching_ledger_revision(raw, course, expected):
    """Reproduce ledger hashes after translation-line deletion, byte-preserving.

    Metadata keys are ASCII. Keep every retained byte, including BOM/newlines;
    never re-encode source or manufacture an old source hash from chart names.
    """
    lines = raw.splitlines(keepends=True)
    for count in range(len(TRANSLATION_METADATA) + 1):
        for omitted in combinations(TRANSLATION_METADATA, count):
            retained, in_chart = [], False
            for line in lines:
                token = line.strip().upper()
                if token.split(b' ', 1)[0] == b'#START':
                    in_chart = True
                if in_chart or line.lstrip().split(b':', 1)[0].upper() not in {k.encode() for k in omitted}:
                    retained.append(line)
                if token == b'#END':
                    in_chart = False
            projected = b''.join(retained)
            hashed = sha256(projected).hexdigest()
            if ledger_revision(hashed, course) == expected:
                return list(omitted), hashed
    return None


def ledger_revision(source_hash, course):
    if course not in AGENT_COURSES or not isinstance(source_hash, str) or not _HASH.fullmatch(source_hash):
        raise ValueError('Invalid ledger source binding')
    return _digest(['ledger', source_hash.upper(), AGENT_COURSES[course], course])


def score_identity(revision, rule):
    if not isinstance(rule, dict) or any(type(rule.get(k)) is not int or rule[k] <= 0 for k in SCORING_FIELDS):
        raise ValueError('Missing exact integer scoring tuple')
    return _digest([revision, RULESET, [rule[k] for k in SCORING_FIELDS]])


def map_snapshot(snapshot, authority, rules, *, sources=None, source_hashes=None):
    """Return every input row independently, keyed by producer song:course.

    sources/source_hashes are dictionaries keyed by song:course. A source hash
    alone can prove the explicit producer ledger identity only; it cannot prove
    a materialized TJA revision. Authority status and cryptographic identity are
    deliberately separate fields. Missing source never confirms equivalence.
    """
    sources = sources if isinstance(sources, dict) else {}
    source_hashes = source_hashes if isinstance(source_hashes, dict) else {}
    charts = authority.get('charts', {}) if isinstance(authority, dict) else {}
    catalog_revision = authority.get('catalogRevision') if isinstance(authority, dict) else None
    catalog_valid = isinstance(catalog_revision, str) and bool(_HASH.fullmatch(catalog_revision))
    rules_by_key, conflicts = {}, set()
    for rule in rules if isinstance(rules, (list, tuple)) else ():
        if not isinstance(rule, dict):
            continue
        key = (rule.get('id'), rule.get('level'))
        if any(type(v) is not int for v in key):
            continue
        if key in rules_by_key and rules_by_key[key] != rule:
            conflicts.add(key)
        rules_by_key[key] = rule
    out = {}
    for item in snapshot.charts:
        key = f'{item.song_id}:{item.level}'
        canonical = f'song:{item.song_id}:course:{item.level}'
        row = dict(agentChartKey=key, agentSongId=item.song_id, agentCourse=item.level,
            agentChartIdentity=item.chart_identity, agentChartRevision=item.chart_revision,
            canonicalChartId=canonical, catalogRevision=catalog_revision, chartRevision=None,
            sourceHash=None, catalogIdentityStatus='unavailable', identityStatus='unavailable',
            revisionStatus='unavailable', scoreStatus='unavailable', revisionMethod=None,
            sourceRevision=AGENT_SOURCE_REVISION, transformedMetadata=[], producerSourceHash=None,
            sourcePattern='explicit-canonical-catalog-source', reasonCodes=[], limitations=[
                'producer-revision-is-conservative-full-source-not-a-course-only-timeline',
                'audio-and-offset-equivalence-not-asserted'])
        out[key] = row
        catalog = charts.get(key) if isinstance(charts, dict) else None
        if not (catalog_valid and isinstance(catalog, dict) and catalog.get('chartId') == canonical
                and catalog.get('sourceSongId') == item.song_id and catalog.get('difficulty') == item.level
                and catalog.get('exists') is True
                and catalog.get('policies', {}).get('cn_current_playable', {}).get('eligible') is True):
            row['reasonCodes'].append('canonical_catalog_binding_unavailable')
            continue
        row['catalogIdentityStatus'] = 'verified'
        rule = rules_by_key.get((item.song_id, item.level))
        if (item.song_id, item.level) in conflicts:
            row['reasonCodes'].append('ambiguous_score_rule')
            continue
        if not isinstance(rule, dict) or (rule.get('star') is not None and rule['star'] != catalog.get('officialStar')):
            row['reasonCodes'].append('score_rule_missing_or_star_mismatch')
            continue
        raw = sources.get(key)
        source_hash = source_hashes.get(key)
        if raw is not None:
            if not isinstance(raw, bytes):
                row['reasonCodes'].append('invalid_source_bytes')
                continue
            actual_hash = sha256(raw).hexdigest()
            if source_hash is not None and source_hash != actual_hash:
                row['reasonCodes'].append('source_hash_mismatch')
                continue
            source_hash = actual_hash
        if not isinstance(source_hash, str) or not _HASH.fullmatch(source_hash):
            row['reasonCodes'].append('source_bytes_or_ledger_hash_unavailable')
            continue
        row['sourceHash'] = source_hash.lower()
        row['chartRevision'] = f'bot-local-tja-sha256:{source_hash.lower()}:{BOT_COURSES[item.level]}'
        try:
            ledger = ledger_revision(source_hash, item.level)
            projection = matching_source_revision(raw, item.level, item.chart_revision) if raw is not None else None
            ledger_projection = (matching_ledger_revision(raw, item.level, item.chart_revision)
                                 if projection is None and raw is not None else None)
            if projection is not None:
                row['revisionStatus'] = 'verified'
                row['revisionMethod'] = ('producer-normalized-full-source' if not projection
                    else 'producer-exact-translation-metadata-projection')
                row['transformedMetadata'] = projection
            elif item.chart_revision == ledger:
                row['revisionStatus'] = 'verified'
                row['revisionMethod'] = 'producer-ledger-exact-source-hash'
                row['limitations'].append('producer-ledger-source-was-not-materialized')
                row['producerSourceHash'] = source_hash.lower()
            elif ledger_projection is not None:
                row['revisionStatus'] = 'verified'
                row['revisionMethod'] = 'producer-ledger-exact-translation-metadata-projection'
                row['transformedMetadata'], row['producerSourceHash'] = ledger_projection
                row['limitations'].append('producer-ledger-source-was-not-materialized')
            else:
                row['reasonCodes'].append('producer_revision_not_reproduced')
                row['limitations'].append('difference-cannot-be-classified-without-producer-source')
                continue
            expected_identity = score_identity(item.chart_revision, rule)
            if expected_identity != item.chart_identity:
                row['identityStatus'] = row['scoreStatus'] = 'mismatch'
                row['reasonCodes'].append('producer_scoring_identity_mismatch')
                continue
            row['identityStatus'] = row['scoreStatus'] = 'verified'
            row['reasonCodes'].append('exact_producer_identity_reproduced')
        except ValueError as exc:
            row['reasonCodes'].append(str(exc))
    counts = Counter()
    for row in out.values():
        for field in ('catalogIdentityStatus', 'identityStatus', 'revisionStatus', 'scoreStatus'):
            counts[field + ':' + row[field]] += 1
    return dict(version=VERSION, agentSourceRevision=AGENT_SOURCE_REVISION,
                identitySource=IDENTITY_SOURCE, charts=out, coverage=dict(inputCharts=len(snapshot.charts), **counts))
