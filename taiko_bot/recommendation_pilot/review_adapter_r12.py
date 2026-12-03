"""Exact R1.1 Owner-review linkage and conservative, traceable field coding.

No chart-ID rules or learned labels. Ambiguous text remains unknown; source text
stays in the caller's private export, never in portable aggregate statistics.
"""
from collections import Counter
from copy import deepcopy
from hashlib import sha256
import json
import re

VERSION = 'bot-r1.2-owner-feedback/1'
EMPTY = {'', '____', '___', '待填写', 'pending'}


def digest(value):
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
        separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def signal(value, text, field, **extra):
    return dict(value=value, evidenceText=text, field=field,
                interpretation='explicit-vocabulary' if value is not None else 'unclassified', **extra)


def classify(raw):
    """Deterministic vocabulary, not a substitute for Owner-authored labels.

    A field's '合适' must not migrate to a different semantic field. Target
    assessment on a non-score action means perceived action difficulty only.
    """
    p,t,i,n = (raw[k] for k in ('plausibility','target_assessment','interest','notes'))
    plausibility = {'合适':'suitable','过难':'too_difficult','太难了':'too_difficult',
                    '略高':'slightly_high','略低':'slightly_low'}.get(p)
    target = {'合适':'appropriate','过难':'too_high','太难了':'too_high','太高':'too_high',
              '高':'too_high','略高':'slightly_high','低':'too_low','太低':'too_low','略低':'slightly_low'}.get(t)
    interest = None
    if i:
        if '不太想' in i and any(x in i for x in ('但可以试试','但想试试','不过可以试试')):
            interest = 'mixed'
        elif any(x in i for x in ('暂时不想','暂时没有','不怎么想')):
            interest = 'defer'
        elif any(x in i for x in ('不想','不太想','不感兴趣','不喜欢','没什么兴趣')):
            interest = 'not_interested'
        elif any(x in i for x in ('想打','想推进','想试','可以打','可以试','会去刷','会尝试','可能会')):
            interest = 'conditional' if any(x in i for x in ('想刷','可能','但')) else 'willing'
    # Notes can state interest explicitly, but never repair a missing ability label.
    interest_text, interest_field = i, 'interest'
    if interest is None and n and not any(x in n for x in ('不想','不太想','不感兴趣','没什么兴趣')) and any(x in n for x in ('想试试','可以试试','玩玩看','可以打打看')):
        interest, interest_text, interest_field = 'willing', n, 'notes'
    technical = training = None
    alternatives = []
    if n:
        if any(x in n for x in ('用户不会','技术前提不具备','不会该技术')):
            technical = 'prerequisite_missing'
        elif '难点' in n and '集中' in n:
            technical = 'concentrated_difficulty'
        if any(x in n for x in ('不太能训练','训练刺激不足','没有训练价值','不适合训练','不适合练习')):
            training = 'insufficient'
        elif '训练' in n and any(x in n for x in ('可能更好','更适合')):
            training = 'alternative_dimension'
            alternatives = [key for label,key in (('体力','stamina'),('复合','complex'),('高速','speed'),('节奏','rhythm')) if label in n]
            technical = technical or 'dimension_mismatch'
        elif any(x in n for x in ('适合练习','高速练习','适合训练')):
            training = 'suitable'
    repeat = bool(n and any(x in n for x in ('近期打过很多次','反复游玩','最近反复练')))
    return dict(plausibility=signal(plausibility,p,'plausibility'),
        target_assessment=signal(target,t,'target_assessment'),
        interest=signal(interest,interest_text,interest_field),
        technical_mismatch=signal(technical,n,'notes'),
        training_value=signal(training,n,'notes',suggestedDimensions=alternatives),
        recent_repetition=signal(True if repeat else None,n,'notes'), notes=n)


def parse_owner_review(markdown, original, *, known_at, original_markdown):
    """Require every frozen case exactly once; validate keys AND displayed body.

    Original exactReviewKey is recomputed using its frozen inputs, preventing a
    caller from simply pasting valid-looking IDs onto a different report.
    """
    if len(markdown.encode()) > 2*1024*1024:
        raise ValueError('Owner review too large')
    def immutable_body(text):
        return '\n'.join(line.rstrip() for line in text.splitlines()
                         if not line.startswith('评价：')).strip()
    if immutable_body(markdown) != immutable_body(original_markdown):
        raise ValueError('Frozen review display changed outside feedback fields')
    if original.get('schema') != 'bot-r1.1-real-owner-review/1':
        raise ValueError('Unsupported frozen review')
    originals = {c['caseId']:c for c in original['cases']}
    if len(originals) != len(original['cases']):
        raise ValueError('Duplicate original case')
    blocks = re.split(r'^### \d+\. ', markdown, flags=re.M)[1:]
    output, seen = [], set()
    for block in blocks:
        ids = re.findall(r'案例键：`([^`]+)`；精确评价键：`([0-9a-f]{64})`',block)
        charts = re.findall(r'Canonical Chart ID：`([^`]+)`',block)
        if len(ids)!=1 or len(charts)!=1:
            raise ValueError('Missing or ambiguous review identity')
        case_id,key = ids[0]
        if case_id not in originals or case_id in seen:
            raise ValueError('Unknown or duplicate reviewed case')
        c=originals[case_id]
        frozen=deepcopy(c);frozen.pop('exactReviewKey')
        expected=digest(dict(playerSnapshot=original['player']['scoreSha256'],
                            catalog=original['catalog']['catalogRevision'],case=frozen))
        if key!=c['exactReviewKey'] or key!=expected or charts[0]!=c['canonicalChartId']:
            raise ValueError('Owner review binding mismatch')
        # The title, mode/rank and exact original model data remain in the frozen JSON.
        header=block.splitlines()[0].strip()
        if header!=f"{c['title']} · {c['difficultyName']}":
            raise ValueError('Review title/difficulty changed')
        if f"原入口 `{c['mode']}` 排名 #{c['originalRank']}。" not in block:
            raise ValueError('Review mode/rank changed')
        matches=re.findall(r'^评价：(.*?)；目标高低：(.*?)；兴趣反馈：(.*?)；原因/建议：(.*)$',block,re.M)
        if len(matches)!=1:
            raise ValueError('Missing or duplicated review fields')
        raw={name:(None if text.strip() in EMPTY else text.strip()) for name,text in zip(
            ('plausibility','target_assessment','interest','notes'),matches[0])}
        if all(value is None for value in raw.values()):
            raise ValueError('Unfilled review case')
        scope=dict(caseId=case_id,exactReviewKey=key,canonicalChartId=charts[0],
            scoreRevision=original['player']['scoreSha256'],catalogRevision=original['catalog']['catalogRevision'])
        feedback=dict(schema=VERSION,scope=scope,knownAt=known_at,
            evidenceRef='owner-review:'+sha256(markdown.encode()).hexdigest()+':'+case_id,
            raw=raw,**classify(raw))
        feedback['assessmentKind']='score_target' if c['originalTarget']['score'] is not None else 'action_difficulty'
        output.append(feedback);seen.add(case_id)
    if seen != set(originals):
        raise ValueError('Missing frozen cases')
    return output


def aggregate_reviews(reviews):
    """Portable counts only. No IDs, keys, notes, scores or individualized labels."""
    if len({r['scope']['exactReviewKey'] for r in reviews})!=len(reviews):
        raise ValueError('Duplicate feedback would bias evaluation')
    fields=('plausibility','target_assessment','interest','technical_mismatch','training_value')
    return dict(schema=VERSION,caseCount=len(reviews),
        counts={k:dict(Counter(r[k]['value'] or 'unknown' for r in reviews)) for k in fields},
        missingRawFields={k:sum(r['raw'][k] is None for r in reviews)
            for k in ('plausibility','target_assessment','interest','notes')},
        semantics='Owner development/review labels; not heldout outcomes or success rates')
