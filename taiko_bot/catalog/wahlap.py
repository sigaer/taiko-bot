"""Observed Wahlap song-list contract, independent of player score requests."""
from __future__ import annotations
import hashlib
import json
import time
from datetime import datetime, timezone

ENDPOINT = 'https://wl-taiko.wahlap.net/api/user/all/songs'

class IncompleteAuthority(ValueError):
    pass

def canonical_bytes(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode()

def validate_pages(pages):
    """Total counts API rows, including category duplicates, not unique IDs."""
    if not pages:
        raise IncompleteAuthority('NO_PAGES')
    total = None; rows = []; terminal = False
    for index, page in enumerate(pages, 1):
        value = page['payload']; query = page['query']
        if query != {'page': index, 'pageSize': pages[0]['query']['pageSize'], 'sort': 1}:
            raise IncompleteAuthority('PAGE_SEQUENCE')
        if value.get('status') != 0 or not 200 <= page['httpStatus'] < 300:
            raise IncompleteAuthority('API_REJECTED')
        data = value.get('data', {}); part = data.get('list'); count = data.get('total')
        if type(count) is not int or count <= 0 or count > 20000 or not isinstance(part, list):
            raise IncompleteAuthority('BAD_ENVELOPE')
        if total is None: total = count
        if total != count or len(part) > query['pageSize'] or terminal:
            raise IncompleteAuthority('UNSTABLE_PAGINATION')
        if not part: terminal = True
        rows.extend(part)
    if not terminal or len(rows) != total:
        raise IncompleteAuthority('MISSING_ROWS_OR_TERMINAL_PAGE')
    by_id = {}; duplicates = []
    for row in rows:
        if not isinstance(row, dict) or type(row.get('id')) is not int or row['id'] <= 0:
            raise IncompleteAuthority('INVALID_ID')
        for d in range(1, 6):
            if type(row.get(f'level_{d}')) is not int or not 0 <= row[f'level_{d}'] <= 10:
                raise IncompleteAuthority('INVALID_DIFFICULTY')
        sid = row['id']
        if sid in by_id:
            previous = by_id[sid]
            if any(previous.get(k) != row.get(k) for k in ['song_name_jp',*[f'level_{d}' for d in range(1,6)]]):
                raise IncompleteAuthority('DUPLICATE_ID_CONFLICT')
            duplicates.append({'id': sid, 'type': row.get('type'), 'sort': row.get('sort'), 'open_day': row.get('open_day')})
        else: by_id[sid] = row
    return {'rows': rows, 'byId': by_id, 'duplicateCategories': duplicates,
        'sourceRevision': hashlib.sha256(canonical_bytes([{k:v for k,v in row.items() if k!='isPlayed'} for row in rows])).hexdigest(),
        'manifest': {'source': ENDPOINT, 'complete': True, 'totalRows': total, 'uniqueSongs': len(by_id),
            'fetchedAt': pages[-1]['fetchedAt'], 'pages': [{k: p[k] for k in ['query','httpStatus','fetchedAt','sha256','bytes']} for p in pages],
            'semantics': 'Song listing plus offered difficulty metadata; no independent chart release field; not proof of physical cabinet availability.'}}

def fetch(session, *, page_size=500, pause_seconds=2):
    """Caller supplies authentication privately. Never logs session/headers."""
    pages = []
    for number in range(1, 43):
        query = {'page':number,'pageSize':page_size,'sort':1}
        response = session.post(ENDPOINT, json=query, timeout=(10,35),stream=True)
        try:
            if not 200<=response.status_code<300:raise IncompleteAuthority('HTTP_STATUS_'+str(response.status_code))
            chunks=[];received=0
            for chunk in response.iter_content(65536):
                received+=len(chunk)
                if received>2_000_000:raise IncompleteAuthority('PAGE_SIZE_LIMIT')
                chunks.append(chunk)
            body=b''.join(chunks)
        finally:response.close()
        page = {'query':query,'payload':json.loads(body),'httpStatus':response.status_code,'raw':body,
            'fetchedAt':datetime.now(timezone.utc).isoformat(),
            'sha256':hashlib.sha256(body).hexdigest(),'bytes':len(body)}
        pages.append(page)
        if page['payload'].get('status') != 0: raise IncompleteAuthority('API_REJECTED')
        if page['payload'].get('data',{}).get('list') == []: return validate_pages(pages), pages
        time.sleep(pause_seconds)
    raise IncompleteAuthority('PAGE_LIMIT')
