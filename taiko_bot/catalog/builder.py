"""Deterministic identity/policy projection. No player data, network or IO."""
from __future__ import annotations
from copy import deepcopy
import hashlib
from .wahlap import canonical_bytes
from .policies import POLICY_VERSION, FEATURES, evaluate
from .identity import identities

SCHEMA_VERSION = 1

def build(authority, metadata, *, model_keys=None, coverage=None, source_manifest=None, search_aliases=None, previous=None, builder_identity=None, position_reference=None):
    if authority.get('manifest',{}).get('complete') is not True:
        raise ValueError('COMPLETE_OFFICIAL_AUTHORITY_REQUIRED')
    model_keys = model_keys or {}; coverage = coverage or {}
    official = authority['byId']; by_id = {}; aliases = {}; conflicts = []
    for row in metadata:
        sid = int(row['id'])
        if sid in by_id: raise ValueError('DUPLICATE_METADATA_ID')
        by_id[sid] = deepcopy(row)
    for sid, row in official.items():
        if sid not in by_id: by_id[sid] = deepcopy(row)
    for sid, row in by_id.items():
        aliases[str(sid)] = sid
    for sid, row in by_id.items():
        for old in row.get('legacy_ids', []):
            key = str(int(old))
            if key in aliases and aliases[key] != sid:
                conflicts.append({'alias':key,'owners':[aliases[key],sid]})
            else: aliases[key] = sid
    conflicted = {owner for c in conflicts for owner in c['owners']}
    stable_ids,source_aliases=identities(by_id,previous)
    for sid in official:
        source_aliases.append({'namespace':'wahlap','key':str(sid),'songId':stable_ids[sid],'evidence':authority['sourceRevision']})
    charts = {}; songs = []
    for sid in sorted(by_id):
        song = by_id[sid]; source = official.get(sid)
        metadata_levels={str(d):song.get(f'level_{d}') for d in range(1,6)}
        if source:
            for d in range(1,6):
                if source[f'level_{d}']>0:song[f'level_{d}']=source[f'level_{d}']
        cn_keys = []; recommendation_keys = {profile:[] for profile in model_keys}
        for difficulty in range(1,6):
            key = f'{sid}:{difficulty}'
            feature = coverage.get(key, {})
            try:
                if not isinstance(feature,dict): raise TypeError('coverage record')
                vector = {name:feature.get('features',{}).get(name,'UNAVAILABLE') for name in FEATURES}
                if any(value not in ('AVAILABLE','PARTIAL','UNAVAILABLE','NEEDS_VALIDATION') for value in vector.values()): raise ValueError('coverage status')
                raw = feature.get('rawAvailability','UNKNOWN')
                status = feature.get('parserStatus','UNAVAILABLE')
                diagnostics = feature.get('diagnostics',[])
            except (TypeError, AttributeError, ValueError):
                feature={}
                vector = {name:'UNAVAILABLE' for name in FEATURES}; raw='UNKNOWN'; status='INVALID'; diagnostics=['COVERAGE_RECORD_INVALID']
            offered = source is not None and source[f'level_{difficulty}'] > 0
            # Coverage has records for absent COURSES too; record presence is
            # not evidence that a chart exists.
            exists = offered or _positive(song.get(f'level_{difficulty}'))
            raw_course = 'PARSED' if status in ('COMPLETE','PARTIAL') else 'UNAVAILABLE'
            if raw!='AVAILABLE' or not feature.get('sourceHash') or status in ('INVALID','UNSUPPORTED','UNAVAILABLE'):
                vector={name:'UNAVAILABLE' for name in FEATURES}
            double = any('双打' in str(song.get(name,'')) for name in ('song_name','song_name_jp'))
            policy = evaluate(known=exists, official_song=source is not None, offered_difficulty=offered,
                has_model={profile:(sid,difficulty) in keys and not double for profile,keys in model_keys.items()},
                feature_coverage=vector,identity_conflict=sid in conflicted)
            charts[key] = {'chartId':f'{stable_ids[sid]}:course:{difficulty}','songId':stable_ids[sid],
                'sourceSongId':sid,'difficulty':difficulty,'exists':exists,
                'cnDifficultyEvidence':'OFFERED_METADATA' if offered else 'NOT_OFFERED_METADATA' if source else 'SONG_NOT_LISTED',
                'metadataStar':metadata_levels[str(difficulty)],'officialStar':source[f'level_{difficulty}'] if source else None,
                'rawAvailability':raw,'parserStatus':status,'parserVersion':feature.get('parserVersion'),
                'rawCourseStatus':raw_course,
                'sourceHash':feature.get('sourceHash'),'diagnostics':diagnostics,'features':vector,'policies':policy}
            if policy['cn_current_playable']['eligible']: cn_keys.append(difficulty)
            for profile, result in policy['recommendation_eligible'].items():
                if result['eligible']: recommendation_keys[profile].append(difficulty)
        # Legacy display projection is derived here only. Original metadata is retained above.
        song['metadataShelfStatus'] = song.pop('shelf_status', None)
        song.pop('isPlayed',None)  # Authenticated account state is not catalog metadata.
        # Non-CN display buckets retain the historical source grouping. Neither
        # bucket can authorize CN; that decision was made from the API above.
        song['shelf_status'] = 0 if source else 2 if song['metadataShelfStatus']==2 else 1
        song['catalog'] = {'songId':stable_ids[sid],'cnRelease':'LISTED' if source else 'NOT_IN_CURRENT_CATALOG',
            'statusSource':authority['manifest']['source'], 'cnCurrentPlayable':cn_keys,
            'recommendationEligible':recommendation_keys,'catalogDisplay':True,'historicalScore':True,
            'officialLevels':{str(d):source[f'level_{d}'] for d in range(1,6)} if source else {},
            'metadataLevels':metadata_levels,
            'sourceAlias':{'namespace':'wahlap' if source else song.get('catalog_source','legacy-catalog'),'key':str(sid)}}
        songs.append(song)
    from .positions import project_positions
    positions=project_positions(authority,position_reference)
    body = {'positions':positions,'schemaVersion':SCHEMA_VERSION,'policyVersion':POLICY_VERSION,
        'builder':builder_identity or {'kind':'synthetic-test'},
        'sourceRevision':authority['sourceRevision'],'songs':songs,'charts':charts,'aliases':aliases,
        'identityConflicts':conflicts,'sourceAliases':source_aliases,'searchAliases':deepcopy(search_aliases or []),
        'sourceManifest':[authority['manifest'],*(source_manifest or [])]}
    revision = hashlib.sha256(canonical_bytes(body)).hexdigest()
    body['catalogRevision'] = revision
    for song in songs: song['catalog'].update(catalogRevision=revision,policyVersion=POLICY_VERSION)
    return body

def _positive(value):
    try: return not isinstance(value,bool) and 0 < float(value) <= 10
    except (ValueError,TypeError): return False
