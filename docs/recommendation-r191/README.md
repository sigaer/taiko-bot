# BOT-R1.9.1 — Final Stability Acceptance

Final offline decision refinement on the original
`candidate/bot-r1-algorithm-optimization` branch, starting at actual HEAD
`2515954bce5ccd2d1d694d7cc31b9c58386d6b07`. The reviewed R1.9 implementation is
`1a68dbc762c3bcb70b924fb9ca3599ca75bb624a`. No historical predictor or output is
overwritten. V1, V2, M0 and R1.3–R1.9 remain unchanged, with the 20 IPS reference.

**Code Validation Passed; Prediction Validation Pending; Real Recommendation
Review Pending; Owner Accepted / Rejected unset for R1.9.1.** The prior owner's
partial acceptance and exact comments are preserved privately. The owner decides
whether the changed targets are acceptable; this update does not declare a model
winner. Freeze R1.9 after this delivery and stop algorithm expansion.

## Scope and semantics

- `evidence_r191.py` exposes the independent model and family-isolated calibration
  evidence behind confidence. High requires both models' strong audited support,
  compatible intervals and no unresolved negative structural signal. Both models
  use the same player snapshot; this does not imply statistically independent
  experiments. Unknown itself grants no confidence grade.
- Existing multi-family negative rhythm warnings now block executable numerical
  targets when their magnitude cannot be reliably calibrated. A single family or
  missing rhythm alone does not establish a veto or a personal weakness.
- Normal Performance means no replicated adjusted residual bias, not proven
  technical mastery. Numerical challenge relaxation also requires actual fit and
  audit family counts, rather than trusting that label alone.
- V2 Stable remains unsupported. Its PB Q25 reference cannot supply a stable
  estimate or satisfy original B4 stable evidence. V1 supplies stable semantics.

## Bounded target refinement

`target_acceptance_r191.py` consumes frozen R1.9 predictions, residuals and decisions;
it does not refit either predictor or alter historical outputs.

For Medium, constrain a stable target to the selected model's empirical PB error
lower bound **minus the original V1 PB-to-stable gap**, as well as the original
stable target. Apply this even when the PB challenge is unavailable. If the result
has no positive gain over current PB, omit the numerical suggestion. This PB-error
constraint is conservative policy, not a validated repeated-play success rate.

For a structurally simple High challenge, use the selected model's corrected PB
center plus the **Q75 of its existing local calibration residuals** times the Core
reference ceiling. Require at least five independent calibration families and a
positive Q75. Bound the resulting challenge by both models' empirical interval
upper endpoints, unchanged Core PB support, original B4's stretch bound and the
20 IPS ceiling. Positive correction is no longer unconditionally clipped to a
V2 raw median forecast. V2's raw prediction stays unchanged. This is a declared
challenge-position policy; Q75 is not a personal 75% success probability, and
improved predictive accuracy is not claimed.

The structural screen uses complete cached note evidence: a majority of rapid
intervals at 8th/16th subdivisions, no faster-than-24th or repeated irregular rapid
subdivisions, no 12↔24 switches, and no continuous 24th chain beyond a two-note
interval. BPM must fall within the permitted fit families' Q75;
mean squared density/run demand, each divided by its fit-family Q75, must be ≤1.
This accounts for a short burst differently from a sustained run, without fitting
song-specific bonuses. It is a descriptive eligibility screen, not a new difficulty
or interest model. No song name or ID appears in either decision module.

Accepted prior recommendations are retained through a generic owner-feedback
record, subject to current evidence and score constraints. Safety/validity checks
are not bypassed by an acceptance label. The retention rule was verified on all
24 previously accepted or broadly accepted displayed recommendations.

## Cohort and ranking

Every final stable/challenge slot records PB and target positions against frozen
Q25/Q50/Q75, including absent targets. A PB-below-Q25 / target-above-Q75 crossing
requires dual strong personal evidence, compatible intervals and replicated
neutral local residual evidence. Cohort quantiles never generate a target or
serve as personal score ceilings; ESS is not a personal probability.

Reuse the unchanged R1.9 ranking and original B4/A-group composition. Stable and
challenge Top20 remain separate and deduplicated by family. All final executable
targets are checked against original V1 B4 evidence and actual Core tolerances.

## Reproduction and private artifacts

Run every Python invocation under the existing serialized memory QA wrapper:
`bash /home/sigaer/taiko/taiko-forum/scripts/memory/run_qa.sh`.
Use `/opt/taiko-bot/current/bin/python -I` for computation and the existing
`/var/tmp/taiko-r18-excel-venv/bin/python -I` for Excel; production dependencies
remain unchanged. Commands below are relative to `scripts/recommendation_pilot/`.

```text
run_qa.py --r191-only
prepare_r191.py --r19-report R19/comparison.json --predictions R19_PREDICTIONS/predictions.json --feedback OWNER_REVIEW/owner-feedback.json --sequences R19/rhythm-sequences.jsonl.gz --output PREPARED
evaluate_r191.py --inputs PREPARED/inputs.json --core-inputs R173/inputs --qa PASSED_QA_EVIDENCE --output REVIEW
export_excel_r191.py --report REVIEW/comparison.json --output REVIEW/BOT-R1.9.1_最终验收.xlsx
```

Preparation replays 2,404 existing calibration interval summaries exactly from
their frozen fit/audit ledger. It materializes one additional residual quantile;
there is no parameter search or new prediction replay. Actual BPM is read from
the already extracted gzip, without opening or reparsing TJA source files.

Private delivery directory:
`/var/tmp/taiko-bot-r191-20261130/delivery/`.
The workbook has nine columns, a final recommendation sheet, 13 focused cases,
and all 30 prior recommendation rows for owner-feedback tracking. Previous owner
comments and pending R1.9.1 acceptance are shown separately in the same owner
column. Full hashes, neighbors and debug evidence remain in private JSON.

Owner feedback informed this final policy. These reviewed families are regression
cases, not independent validation. The original R1.9 holdout MAE is not reused to
claim R1.9.1 target quality or future-attempt performance. No overall acceptance,
deployment, production default change, main merge, Release, Viewer edit, real
score/DB write, cohort rebuild or full-catalog scan is authorized by this delivery.
