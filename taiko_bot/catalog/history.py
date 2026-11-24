"""Retain explicit historical identities without deriving current CN state."""
from copy import deepcopy

def retain_rows(rows,previous):
    if not previous:return
    incoming={int(value) for sid,row in rows.items() for value in [sid,*row.get('legacy_ids',[])]}
    for row in previous['songs']:
        identifiers={int(value) for value in [row['id'],*row.get('legacy_ids',[])]}
        if incoming & identifiers:continue
        retained=deepcopy(row)
        retained['shelf_status']=retained.get('metadataShelfStatus',retained.get('shelf_status'))
        retained['metadataState']='RETAINED_HISTORICAL'
        rows[int(row['id'])]=retained

def retain_aliases(rows,aliases,previous):
    if not previous:return
    old_by_id={int(row['id']):row for row in previous['songs']}
    for old_row in previous['songs']:
        targets={aliases[str(value)] for value in [old_row['id'],*old_row.get('legacy_ids',[])] if str(value) in aliases}
        if len(targets)!=1:continue
        target=targets.pop();current=rows[target]
        for value in [old_row['id'],*old_row.get('legacy_ids',[])]:
            key=str(value)
            if key not in aliases:
                aliases[key]=target
                if int(value)!=target:current.setdefault('legacy_ids',[]).append(int(value))

def retain_source_aliases(current,previous,stable_ids):
    if not previous:return current
    known=set(stable_ids.values());keys={(row['namespace'],row['key'],row['songId']) for row in current}
    for row in previous.get('sourceAliases',[]):
        key=(row['namespace'],row['key'],row['songId'])
        if row['songId'] in known and key not in keys:
            current.append({**row,'historical':True});keys.add(key)
    return current
