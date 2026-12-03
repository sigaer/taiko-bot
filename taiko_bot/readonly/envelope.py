from datetime import datetime, timezone
import json
from uuid import uuid4

from .files import digest


def now():
    return datetime.now(timezone.utc).isoformat()


def json_bytes(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def provenance(name, kind, sha, at, version=None):
    return dict(id=name, kind=kind, version=version, sha256=sha,
                hashState='VERIFIED' if sha else 'UNAVAILABLE', retrievedAt=at)


def envelope():
    at = now()
    return dict(schemaVersion='taiko-readonly/1', requestId=uuid4().hex, status='OK',
                coverage=dict(status='COMPLETE', scope='Bot catalog and indexed TJA files in registered resource roots',
                              supportedDomains=['song lookup', 'chart identity'], unsupportedDomains=[], omissions=[]),
                parsing=None, freshness=dict(state='UNKNOWN', observedAt=None, verifiedAt=at, reason=None),
                provenance=[], diagnostics=[], data=None, dataSha256=None, error=None)


def warn(result, code, message):
    if any(d['code'] == code for d in result['diagnostics']):
        return
    result['status'] = 'PARTIAL'
    result['coverage']['status'] = 'PARTIAL'
    result['coverage']['omissions'].append(code)
    result['diagnostics'].append(dict(code=code, severity='WARNING', message=message, sourceSpan=None,
                                      affectedDomains=['chart identity'], retryable=False))


def failure(code, message, http_status, *, result=None):
    result = result or envelope()
    if not result['provenance']:
        result['provenance'].append(provenance('resolve_chart', 'CODE', None, now()))
    result.update(status='ERROR', data=None, dataSha256=None,
                  error=dict(code=code, message=message, retryable=http_status == 503,
                             upstreamCode=None, httpStatus=http_status))
    result['coverage'].update(status='UNSUPPORTED', supportedDomains=[], unsupportedDomains=['chart identity'])
    return result
