"""Reuse legacy Owner judgments without fabricating new-model labels or identity matches."""
from collections import Counter
import csv
from dataclasses import dataclass
import hashlib
import io
from pathlib import Path
import re

from .evaluation import case_key

FIELDS = ('case_id', 'iteration_id', 'output_type', 'judgment', 'issue_category',
          'owner_correction', 'owner_notes')
KINDS = {'practice', 'recommendation', 'score', 'reach', 'chart', 'fixed', 'random'}
EMPTY = {'', '留空', 'pending', '待评审', '待评价', '未评审'}
IDENTIFIER = re.compile(r'^[A-Za-z0-9_.:-]{1,160}$')


@dataclass(frozen=True)
class OwnerReview:
    case_id: str
    iteration_id: str
    output_type: str
    judgment: str
    issue_category: str
    owner_correction: str
    owner_notes: str

    @property
    def key(self):
        return case_key(dict(namespace='taiko-agent-owner-review', iteration=self.iteration_id,
                             case=self.case_id, outputType=self.output_type))

    @property
    def revision(self):
        return case_key(dict(zip(FIELDS, (getattr(self, k) for k in FIELDS))))

    @property
    def reviewed(self):
        if self.judgment.casefold() in EMPTY:
            return False
        if self.judgment == '看后面几列':
            return any(value.casefold() not in EMPTY for value in (
                self.issue_category, self.owner_correction, self.owner_notes))
        return True

    def as_review(self):
        return dict(caseKey=self.key, feedbackRevision=self.revision, status='reviewed' if self.reviewed else 'pending',
                    **{field: getattr(self, field) for field in FIELDS})


def load_owner_reviews(path):
    with Path(path).open('rb') as stream:
        raw = stream.read(2 * 1024 * 1024 + 1)
    if len(raw) > 2 * 1024 * 1024:
        raise ValueError('Owner feedback file too large')
    reader = csv.DictReader(io.StringIO(raw.decode('utf-8-sig'), newline=''))
    if tuple(reader.fieldnames or ()) != FIELDS:
        raise ValueError('Unsupported Owner feedback columns')
    reviews, seen = [], set()
    for row in reader:
        if set(row) != set(FIELDS) or any(v is None or len(v) > 8192 for v in row.values()):
            raise ValueError('Invalid Owner feedback row')
        values = {key: value.strip() for key, value in row.items()}
        if (any(not IDENTIFIER.fullmatch(values[k]) for k in ('case_id', 'iteration_id'))
                or values['output_type'] not in KINDS):
            raise ValueError('Invalid Owner feedback identity')
        review = OwnerReview(**values)
        if review.key in seen:
            raise ValueError('Duplicate Owner feedback identity; resolve revision explicitly')
        reviews.append(review)
        seen.add(review.key)
        if len(reviews) > 10000:
            raise ValueError('Too many Owner feedback cases')
    return tuple(reviews), hashlib.sha256(raw).hexdigest()


def review_summary(reviews):
    """Safe counts only; no owner notes, corrected personal targets or guessed score labels."""
    return dict(total=len(reviews), reviewed=sum(r.reviewed for r in reviews),
                pending=sum(not r.reviewed for r in reviews),
                byOutputType=dict(Counter(r.output_type for r in reviews)),
                byJudgment=dict(Counter(r.judgment for r in reviews)),
                hasCorrection=sum(bool(r.owner_correction) for r in reviews),
                quantitativeLabelCount=0,
                labelNote='Qualitative historical judgments; no held-out scores, relevance grades or acceptance events')


def pending_legacy_cases(reviews):
    """Do not ask the Owner to review any already completed legacy case again."""
    return [r.as_review() for r in reviews if not r.reviewed]


def attach_prior_reviews(queue, reviews, verified_case_links):
    """Reuse only explicitly supplied links to the exact legacy output, not song-ID guesses.

    verified_case_links maps a new caseKey to the OwnerReview.key of the *same frozen
    input/target/output*. The CSV itself cannot prove this equivalence. A link manifest
    must be established by the caller using the original case bundle, never title/ID alone.
    Without links, old reviews remain archived and only their pending cases are requeued.
    """
    old = {r.key: r for r in reviews}
    new_keys = {r['caseKey'] for r in queue}
    if not set(verified_case_links) <= new_keys:
        raise ValueError('Unknown current review case')
    if any(key not in old for key in verified_case_links.values()):
        raise ValueError('Unknown legacy review reference')
    output = []
    for item in queue:
        copied = dict(item)
        previous = old.get(verified_case_links.get(item['caseKey']))
        if previous and previous.reviewed:
            if item.get('review') is not None and item['review'] != previous.as_review():
                raise ValueError('Conflicting prior review')
            copied.update(review=previous.as_review(), status='reused')
        output.append(copied)
    return output
