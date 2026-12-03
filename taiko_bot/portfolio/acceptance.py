"""Owner verdicts are bound to one input revision and the exact displayed action."""
from hashlib import sha256
import json
from .contracts import QUOTAS

STATUSES = ('ACCEPT', 'ADJUST', 'REJECT', 'PENDING')
GROUPS = {'A': (('pb', 'flag'), 12), 'B': (('specialist', 'crown'), 6)}


def digest(value):
    data = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)
    return sha256(data.encode()).hexdigest()


def review_rows(bundle):
    scope = [bundle['publication'], bundle['fingerprint'], bundle['catalog_revision']]
    rows = []
    for card in bundle['cards']:
        for goal in card['goals']:
            # Bind the explanation as well as targets. A revised proposal starts pending.
            visible = {k: goal[k] for k in ('module','kind','status','goal','reason','target','challenge')}
            visible.update(summary=goal['evidence']['summary'], confidence=goal['evidence']['confidence'])
            key = digest([scope, card['chart_id'], visible])
            if 'reviewVersions' in bundle:
                from .review_versions import content, version_for
                revision=bundle['reviewVersions'][key]
                if (revision['content'] != digest(content(card,goal))
                        or revision['id'] not in (key, version_for(key,card,goal))):
                    raise ValueError('unbound action version')
                key=revision['id']
            rows.append(dict(id=key, chart_id=card['chart_id'], title=card['title'],
                             course=card['course'], stars=card['stars'], **visible))
    return rows


def metrics(rows, verdicts=None):
    verdicts = verdicts or {}
    ids = {r['id'] for r in rows}
    if len(ids) != len(rows) or set(verdicts)-ids or any(v not in STATUSES for v in verdicts.values()):
        raise ValueError('unbound or invalid Owner verdict')
    def count(modules, required=None):
        target = sum(QUOTAS[m] for m in modules)
        statuses = [verdicts.get(r['id'], 'PENDING') for r in rows if r['module'] in modules]
        counts = {s: statuses.count(s) for s in STATUSES}
        reviewed = len(statuses) - counts['PENDING']
        accepted = counts['ACCEPT']
        result = dict(filled=len(statuses), quota=target, reviewed=reviewed, accepted=accepted,
                      rate=accepted/reviewed if reviewed else None, counts=counts)
        if required is not None:
            full = all(sum(r['module']==m for r in rows)==QUOTAS[m] for m in modules)
            result.update(minimum=required, threshold=required/target,
                          gate='Pending' if not full or reviewed != target else
                          'Passed' if accepted >= required else 'Failed')
        return result
    return dict(modules={name:count((name,)) for name in QUOTAS},
                groups={name:count(members, minimum) for name,(members,minimum) in GROUPS.items()})
