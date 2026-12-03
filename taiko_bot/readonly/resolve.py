"""One query pins a public search index, ID-to-asset mapping and actual TJA bytes."""
from itertools import islice
import json
from pathlib import Path, PurePosixPath

from fuzzywuzzy import fuzz
from sakura_taiko_core.chart.matching import collect_song_course_levels
from sakura_taiko_core.parser.tja_mapping import normalize_song_tja_mapping
from taiko_application.query.song_matching import normalize_song_query, song_similarity
from taiko_bot.catalog_store import CatalogStore

from .blocks import source_blocks
from .envelope import envelope, failure, json_bytes, now, provenance, warn
from .files import catalog_bytes, catalog_signature, digest
from .provider_code import code_fingerprint
from .tja_index import FileIndex


def project(songs):
    fields = ('id', 'song_name', 'song_name_jp', 'level_1', 'level_2', 'level_3', 'level_4', 'level_5',
              'shelf_status', 'regions', 'version', 'resource_source', 'tja_path', 'tja_sha256', 'ourtaiko_difficulties')
    rows = {}
    for song in songs:
        sid = int(song['id'])
        if sid <= 0 or sid in rows:
            raise ValueError('non-unique song identity')
        row = {key: song[key] for key in fields if key in song}
        row['source_version'] = (song.get('resource_metadata') or {}).get('tja_version')
        rows[sid] = row
    return rows


def version_scope(row, requested):
    # A song's release list does not bind its current source bytes to that release.
    source = row['source_version']
    source_versions = [v.strip() for v in source.split('/')] if source else []
    if requested is None:
        return True, source, True
    if requested in source_versions or requested == source:
        return True, requested, True
    return requested in (row.get('version') or []), None, False


def song_hits(snapshot, args):
    if 'songId' in args:
        sid = args['songId']
        title = snapshot.index.id_to_title.get(sid)
        return ([[sid, title]] if title is not None else []), 'exact_id'
    hits, mode = snapshot.query(args['query'], fuzz.ratio)
    if mode != 'fuzzy':
        return hits, mode
    # Bot 0.26.6 exposes only the winner of the final score stage. Keep all
    # qualifying IDs using the *same* prepared terms, similarity and threshold.
    # Preserve the provider's homophone evidence even if edit similarity is low.
    ranked = {int(sid): [sid, title, score] for sid, title, score in hits if score >= 75}
    query = normalize_song_query(args['query'])
    scores = {}
    for sid, title, term in snapshot.index.fuzzy_candidates:
        if term not in scores:
            scores[term] = song_similarity(query, term, fuzz.ratio, allow_partial=True)
        score = scores[term]
        key = int(sid)
        if score >= 75 and (key not in ranked or score > ranked[key][2]):
            ranked[key] = [sid, title, score]
    return sorted(ranked.values(), key=lambda row: -row[2]), mode


def course_sides(row, course, blocks):
    selected = [b for b in blocks if b.course == course]
    sides = [(b.side, b) for b in selected]
    index = ('Easy', 'Normal', 'Hard', 'Oni', 'Edit').index(course) + 1
    declared = [d.get('side', '').upper() for d in row.get('ourtaiko_difficulties') or []
                if d.get('difficulty') == index]
    observed_sides = {side for side, block in sides}
    for side in dict.fromkeys(declared or ([] if sides else ['SINGLE'])):
        if side in ('SINGLE', 'P1', 'P2') and side not in observed_sides:
            sides.append((side, None))
    return sides


def identity_fields(block, level, sha, evidence, basis, exact_song, version_proven):
    reasons = [basis, evidence]
    if not block:
        reasons.append('catalog course only')
    elif block.level != level:
        reasons.append('LEVEL_MISMATCH')
    elif block.branch == 'UNKNOWN':
        reasons.append('BRANCH_UNRESOLVED')
    else:
        reasons.append('registered TJA title, course, level and closed block verified')
    if not version_proven:
        reasons.append('SONG_VERSION_ONLY')
    verified = block and block.level == level and block.branch == 'UNBRANCHED'
    return dict(blockStartLine=block.line if block else None, sourceSha256=sha if block else None,
                branchPath=block.branch if block else 'UNKNOWN', identityReason='; '.join(reasons),
                identityStatus='EXACT' if verified and exact_song and version_proven else 'POSSIBLE')


def catalog_candidates(args, snapshot, mapping, roots, result, index):
    hits, mode = song_hits(snapshot, args)
    for sid, title, *score in hits:
        row = snapshot.projection.get(int(sid))
        if row is None:
            continue
        region = args['region']
        regions = row.get('regions')
        observed_region = 'UNKNOWN'
        if region in ('CN', 'JP'):
            if isinstance(regions, list) and region in regions:
                observed_region = region
            elif region == 'CN' and not isinstance(regions, list) and row.get('shelf_status') in (0, '0'):
                observed_region = 'CN'
            else:
                code = 'JP_COVERAGE_UNKNOWN' if region == 'JP' and not isinstance(regions, list) else 'REGION_NOT_CONFIRMED'
                warn(result, code, 'Requested regional membership is not confirmed; file access is independent.')
        keep, version, version_proven = version_scope(row, args['gameVersion'])
        if not keep:
            if not row.get('version') and not row['source_version']:
                warn(result, 'VERSION_UNKNOWN', 'No release information for a matching song.')
            continue
        levels = collect_song_course_levels(row)
        courses = [c for c in levels if not args.get('course') or args['course'] == c]
        if not courses:
            continue
        blocks, sha, evidence = source_blocks(row, mapping, *roots)
        location = row.get('resource_source') or 'ese', (row.get('tja_path') or '').replace('\\', '/')
        entry = index.files.get(location)
        if sha and (not entry or entry.sha != sha):
            raise ValueError('catalog file and index disagree')
        if evidence == 'SOURCE_HASH_MISMATCH':
            warn(result, evidence, 'Catalog digest differs from the current file. Old identity rejected.')
        if entry and entry.issue:
            warn(result, 'UNSUPPORTED_TJA', entry.issue)
        if sha:
            result['provenance'].append(provenance(f'tja/{sid}', 'TJA', sha, now()))
        basis = mode + (f' score={score[0]}' if score else '')
        for course in courses:
            for side, block in course_sides(row, course, blocks):
                fields = identity_fields(block, levels[course], sha, evidence, basis,
                                         mode in ('exact_name', 'exact_alias', 'exact_id'), version_proven)
                chart_id = f'song/{sid}/{course}/{side}'
                if block:
                    chart_id += f'/{sha}/{block.line}'
                yield dict(chartId=chart_id, songId=int(sid), course=course, side=side,
                           title=title or f'ID{sid}', region=observed_region, scoringVersion=None,
                           fileId=entry.file_id if sha else None, fileSize=entry.stamp[2] if sha else None,
                           gameVersion=version if block else None, **fields)


def physical_candidates(index, location, args, result):
    entry = index.verified(location)
    title = next(iter(entry.titles), PurePosixPath(location[1]).stem)
    if entry.issue:
        warn(result, 'UNSUPPORTED_TJA', entry.issue)
    result['provenance'].append(provenance(entry.file_id, 'TJA', entry.sha, now()))
    for block in entry.blocks or (None,):
        course = block.course if block and block.course in ('Easy', 'Normal', 'Hard', 'Oni', 'Edit') else None
        if args.get('course') and args['course'] != course:
            continue
        if block and course is None:
            warn(result, 'UNSUPPORTED_TJA', 'Unsupported course: ' + block.course)
        line = block.line if block else None
        yield dict(chartId=f'{entry.file_id}/{line or 0}', fileId=entry.file_id, fileSize=entry.stamp[2],
                   songId=None, title=title, course=course, side=block.side if block else None,
                   blockStartLine=line, sourceSha256=entry.sha, branchPath=block.branch if block else 'UNKNOWN',
                   region='UNKNOWN', gameVersion=None, scoringVersion=None, identityStatus='POSSIBLE',
                   identityReason=entry.issue or 'Physical TJA verified; no Bot song identity asserted.')


def all_candidates(args, snapshot, mapping, roots, result, index):
    selected = None
    if 'fileId' in args:
        _, key, _ = args['fileId'].split(':')
        selected = index.by_key.get(key)
        if selected is None or index.files[selected].file_id != args['fileId']:
            warn(result, 'STALE_FILE_ID', 'File identity unavailable or digest changed.')
            return
        ids = [sid for sid, row in snapshot.projection.items()
               if (row.get('resource_source') or 'ese', (row.get('tja_path') or '').replace('\\', '/')) == selected]
        searches = [dict(args, songId=sid) for sid in ids]
    else:
        searches = [args]
    seen = set()
    for search in searches:
        for item in catalog_candidates(search, snapshot, mapping, roots, result, index):
            if selected and item['fileId'] != args['fileId']:
                continue
            seen.add((item['fileId'], item['blockStartLine']))
            yield item
    if 'songId' in args:
        return
    locations = (selected,) if selected else index.search(args['query'])
    for location in locations:
        for item in physical_candidates(index, location, args, result):
            if (item['fileId'], item['blockStartLine']) not in seen:
                yield item


class Resolver:
    def __init__(self, catalogs: Path, ese_root: Path, ourtaiko_root: Path):
        self.catalogs = catalogs
        self.roots = ese_root, ourtaiko_root
        self.index = FileIndex(self.roots)
        self.store = CatalogStore(project=project, read=catalog_bytes, allow_stale=False)
        self.observed = None
        self.code_hash = code_fingerprint()

    def resolve(self, args):
        result = envelope()
        result['provenance'].append(provenance('resolve_chart/provider-code', 'CODE', self.code_hash, now(), 'P0.1'))
        paths = tuple(self.catalogs / name for name in ('song_data.json', 'song_alias.json', 'song_id2tjapath.json'))
        try:
            before = tuple(catalog_signature(p) for p in paths)
            snapshot = self.store.get(*paths[:2], 'readonly')
            raw, mapping_hash = catalog_bytes(paths[2])
            mapping = normalize_song_tja_mapping(json.loads(raw))
            limit = args.get('maxCandidates', 20)
            self.index.refresh()
            offset = args.get('offset', 0)
            matches = all_candidates(args, snapshot, mapping, self.roots, result, self.index)
            found = list(islice(matches, offset, offset + limit + 1))
            if snapshot.signatures != before[:2] or before != tuple(catalog_signature(p) for p in paths):
                raise ValueError('catalog changed during lookup')
        except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError):
            result['freshness'].update(state='STALE' if self.observed else 'UNKNOWN',
                                       observedAt=self.observed, reason='Current catalog generation could not be verified.')
            return failure('SOURCE_UNAVAILABLE', 'Catalog or TJA index unavailable or changing.', 503, result=result)

        at = self.observed = now()
        hashes = dict(zip((p.name for p in paths), (*snapshot.file_hashes, mapping_hash)))
        result['provenance'].extend(provenance(name, 'CATALOG', sha, at) for name, sha in hashes.items())
        result['provenance'].append(provenance('catalog-snapshot', 'INDEX', digest(json_bytes(hashes)), at))
        result['provenance'].append(provenance('CatalogStore/readonly', 'INDEX', snapshot.revision, at))
        result['freshness'].update(state='CURRENT', observedAt=at, verifiedAt=at,
                                   reason='Stable local catalog files at acquisition.')
        if len(found) > limit:
            warn(result, 'CANDIDATES_TRUNCATED', f'More than {limit} candidates. Narrow the request.')
        if not found:
            resolution, action = 'UNMATCHED', None
        elif not offset and len(found) == 1 and found[0]['identityStatus'] == 'EXACT' and not any(d['code'] not in ('JP_COVERAGE_UNKNOWN', 'REGION_NOT_CONFIRMED') for d in result['diagnostics']):
            resolution, action = 'EXACT', None
        else:
            resolution, action = 'AMBIGUOUS', 'Select a fileId or songId and course; use nextOffset for more results.'
        if any(c['identityStatus'] != 'EXACT' for c in found):
            warn(result, 'UNVERIFIED_IDENTITY', 'See candidate identityReason for remaining uncertainty.')
        result['data'] = dict(resolution=resolution, candidates=found[:limit], nextAction=action,
                              nextOffset=offset + limit if len(found) > limit else None)
        result['dataSha256'] = digest(json_bytes(result['data']))
        return result
