"""Freeze reference order; only Wahlap supplies national category membership."""
from taiko_bot.song_positions import GENRES, validate_index

def project_positions(authority, reference=None):
    memberships={name:set() for name in GENRES.values()}
    for row in authority.get('rows',list(authority['byId'].values())):
        if row.get('type') in memberships:memberships[row['type']].add(row['id'])
    if not any(memberships.values()):
        return {'status':'UNAVAILABLE','reason':'CATEGORY_METADATA_UNAVAILABLE','index':None}
    reference_status='UNAVAILABLE';reference_time=None
    try:
        validate_index(reference);reference_status='REFERENCE_ONLY';reference_time=reference['updated_at']
    except (TypeError,ValueError,KeyError):reference=None
    categories={}
    for name,ids in memberships.items():
        ordered=[] if reference is None else [sid for sid in reference['categories'][name]['ordered'] if sid in ids]
        categories[name]={'ordered':ordered,'pending':sorted(ids-set(ordered))}
    index=validate_index({'version':1,'updated_at':authority['manifest']['fetchedAt'],'categories':categories})
    return {'status':'AVAILABLE','membershipSource':'Wahlap Song API','referenceStatus':reference_status,
        'referenceUpdatedAt':reference_time,'semantics':'Reference order only; unmatched current official members remain pending.', 'index':index}
