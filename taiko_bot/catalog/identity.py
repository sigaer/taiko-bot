"""Source namespaces and permanent identity retained across catalog revisions."""
def identities(rows, previous=None):
    old={}
    if previous:
        for song in previous['songs']:
            for source_id in [song['id'],*song.get('legacy_ids',[])]:
                old[int(source_id)]=song['catalog']['songId']
    stable={}; aliases=[]
    for sid,row in rows.items():
        candidates={old[int(i)] for i in [sid,*row.get('legacy_ids',[])] if int(i) in old}
        if len(candidates)>1: raise ValueError('PERMANENT_IDENTITY_MERGE_REQUIRES_REVIEW')
        stable[sid]=next(iter(candidates)) if candidates else f'song:{sid}'
        aliases.append({'namespace':'catalog-id','key':str(sid),'songId':stable[sid],'evidence':'catalog identity'})
        for legacy in row.get('legacy_ids',[]):
            aliases.append({'namespace':'catalog-id','key':str(legacy),'songId':stable[sid],'evidence':'legacy_ids'})
        for field,namespace in [('ourtaiko_ids','ourtaiko'),('wiki_song_nos','taikowiki')]:
            for value in row.get(field,[]):
                aliases.append({'namespace':namespace,'key':str(value),'songId':stable[sid],'evidence':field})
        if row.get('nijiiro_id') is not None:
            aliases.append({'namespace':'nijiiro','key':str(row['nijiiro_id']),'songId':stable[sid],'evidence':'nijiiro_id'})
    return stable,aliases
