"""Inspect Owner-supplied aggregates/reviews in an isolated memory QA run.

No raw Agent player input, network access, production paths, chart scans or score writes.
Original inputs and free-text notes are never copied into the source repository.
"""
import argparse
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT))

from taiko_bot.recommendation_pilot.cohort import load_artifact
from taiko_bot.recommendation_pilot.agent_cohort import AgentSnapshot
from taiko_bot.recommendation_pilot.owner_reviews import load_owner_reviews, review_summary, pending_legacy_cases
from taiko_bot.recommendation_pilot.models import run_models


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cohort', required=True, type=Path)
    parser.add_argument('--reviews', required=True, type=Path)
    args = parser.parse_args()
    evidence = Path(os.environ['QA_EVIDENCE_DIR'])
    allowed = {args.cohort.resolve(), args.reviews.resolve()}
    def guard(event, values):
        if event in ('socket.connect', 'socket.getaddrinfo', 'subprocess.Popen'):
            raise AssertionError('External access forbidden in handoff import')
        if event == 'open' and isinstance(values[0], (str, bytes)):
            path = Path(os.fsdecode(values[0])).resolve()
            if str(path).startswith(('/home/sigaer/taiko/', '/home/sigaer/git/', '/etc/taiko', '/root/.ossutil')):
                if path not in allowed and not path.is_relative_to(Path(os.environ['QA_RUN_DIR'])):
                    raise AssertionError('Production access forbidden')
    sys.addaudithook(guard)
    artifact = load_artifact(args.cohort)
    if not isinstance(artifact, AgentSnapshot):
        raise ValueError('This handoff report requires a native Agent aggregate')
    reviews, review_hash = load_owner_reviews(args.reviews)
    # Probe exact M0 fallback across every aggregate key, using only synthetic PB/goals.
    # This verifies the refusal boundary; it is not a real player recommendation or metric.
    rows = [dict(song_id=r.song_id, level=r.level, title='synthetic fallback probe',
                 score=800000, target_score=1000000, target_key='ziya') for r in artifact.charts]
    result = run_models(rows, artifact=artifact, rating_position=artifact.rating_center,
                        catalog_revision='unverified-synthetic-probe')
    exact = {model: values == rows for model, values in result.items()}
    if not all(exact.values()):
        raise AssertionError('Unverified Agent evidence changed M0')
    summary = dict(status='native-agent-evidence-imported-calibration-blocked',
                   cohort=artifact.diagnostics(), ownerReviews=review_summary(reviews),
                   ownerFeedbackSha256=review_hash, fallbackProbe=dict(rows=len(rows), exactM0=exact),
                   repeatedLegacyReviewsRequested=0, exactLinksToBotCases=0,
                   realBotModelMetrics=None, actualAcceptanceRate=None)
    # Only count/provenance/diagnostic data in the portable summary.
    (evidence / 'agent-handoff-summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2) + '\n')
    # Full notes remain only in Owner's original private CSV. The legacy TODO list
    # contains just keys, never requeues completed cases and has no inferred model label.
    todo = [{k: row[k] for k in ('caseKey', 'feedbackRevision', 'case_id', 'iteration_id', 'output_type', 'status')}
            for row in pending_legacy_cases(reviews)]
    (evidence / 'legacy-owner-review-todo.json').write_text(json.dumps(todo, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == '__main__':
    main()
