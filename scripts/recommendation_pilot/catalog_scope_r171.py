"""Localize metadata refreshes while reusing existing official catalog authority.

A file-level hash change is not evidence that every chart changed. This pure
adapter records resource changes and withdraws only affected frozen technical
payloads. Logical Cohort identity is untouched. It does not parse TJA or fetch
new authority data.
"""
from copy import deepcopy


def scope_catalog(authority, catalog, chart_bundle):
    current = {row['id']:row for row in catalog}
    previous = {row['id']:row for row in authority['songs']}
    scoped, bundle = deepcopy(authority), deepcopy(chart_bundle)
    changed_resources, changed_courses = set(), []
    for sid, old in previous.items():
        new = current.get(sid)
        if new is None or new.get('resource_revision') != old.get('resource_revision'):
            changed_resources.add(sid)
        for course in range(1, 6):
            key = f'{sid}:{course}'
            chart = scoped['charts'].get(key)
            if chart is None:
                continue
            old_level = old.get('catalog', {}).get('metadataLevels', {}).get(str(course), old.get(f'level_{course}'))
            new_level = new.get(f'level_{course}') if new else None
            shelf_changed = new is not None and new.get('shelf_status') != old.get('metadataShelfStatus', old.get('shelf_status'))
            alias_changed = new is not None and new.get('legacy_ids', []) != old.get('legacy_ids', [])
            if new is None or old_level != new_level or shelf_changed or alias_changed:
                changed_courses.append(chart['chartId'])
                chart['policies']['cn_current_playable'] = dict(eligible=False,
                    reasons=['LOCAL_METADATA_CHANGED_SINCE_OFFICIAL_AUTHORITY'],
                    semantics='local evidence needs refresh; not proof of actual removal')
    withdrawn = set()
    for contexts in bundle.get('candidateContexts', {}).values():
        for context in contexts.values():
            feature = context.get('technicalFeatures') or {}
            chart = feature.get('binding', {}).get('canonicalChartId')
            if chart and (int(chart.split(':')[1]) in changed_resources or chart in changed_courses):
                context['technicalFeatures'] = dict(status='unknown', features={},
                    reason='local_resource_or_catalog_metadata_changed_since_extraction')
                withdrawn.add(chart)
    return scoped, bundle, dict(
        authorityRevision=authority['catalogRevision'],
        officialSource=authority['sourceManifest'][0],
        membershipAndDifficultyMetadataUnchanged=not changed_courses and set(current)==set(previous),
        resourceMetadataChangedSongs=sorted(changed_resources),
        affectedAvailabilityCharts=sorted(changed_courses), withdrawnTechnicalCharts=sorted(withdrawn),
        newMetadataSongs=sorted(set(current)-set(previous)),
        semantics='existing official authority plus current local metadata comparison; resource hash differences do not block Cohort')
