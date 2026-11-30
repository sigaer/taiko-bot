# R1.9 candidate validation — 2026-11-30

Status: **Code Validation Passed**; **Prediction Validation Pending**.
Initial real recommendation review received: **partially accepted; revisions
required**. No overall Owner Accepted or deployment approval is recorded.

The frozen baseline is `8180b20b15395356a46a1d071cae33b2b5c40f74`.
This is an offline candidate on the original candidate branch. No deployment,
main merge, Release, Viewer change, production default switch, score/DB write,
cohort regeneration or whole-catalog rescan was performed.

## Actual coverage

- 1,490 effective player records; all 1,439 valid PB candidates processed.
- Fixed family split: 911 train, 276 validation, 252 final holdout charts.
- V1 outputs: 1,326; V2 outputs: 1,252. Missing predictions remain explicit.
- Rhythm attempted 1,439 candidates through 1,108 distinct mapped files:
  1,330 successful, 8 partial, 94 unsupported, 4 missing, 3 parser failures.
- General residual quality, V1: 834 strong / 357 supported / 62 poor / 186 unknown.
  V2: 767 strong / 353 supported / 31 poor / 288 unknown.
- Without eligible rhythm, 87 V1 and 78 V2 candidates still receive a general
  residual judgment. Missing rhythm does not erase general prediction evidence.
- Calibrated interval relation: 1,136 Agreement, 8 Divergence, 102 V1 Only,
  7 V2 Only and 186 Unresolved.
- Eleven exact-timeline duplicate groups were identified; transitive aliases and
  the additional duplicate families were joined before splitting.

## Snapshot error results

Each raw/calibrated pair below uses the same eligible charts. Scores are points;
these are PB snapshot errors, not future-attempt success probabilities. Raw full
coverage, normalized distributions and stratified biases remain in private JSON.

| Model | Split | Charts / families | Raw MAE | Calibrated MAE | Rhythm-adjusted MAE |
|---|---|---:|---:|---:|---:|
| V1 | train OOF | 710 / 603 | 23,585.08 | 18,038.18 | 18,038.18 |
| V1 | validation | 227 / 193 | 21,487.00 | 15,672.64 | 15,672.64 |
| V1 | final holdout | 198 / 164 | 23,682.83 | 17,124.65 | 17,124.65 |
| V2 | train OOF | 655 / 575 | 18,725.05 | 18,069.05 | 18,069.05 |
| V2 | validation | 213 / 187 | 16,086.34 | 15,095.63 | 15,095.63 |
| V2 | final holdout | 191 / 162 | 18,655.92 | 17,601.36 | 17,601.36 |

Final holdout median absolute errors are 11,695 (V1) and 11,440 (V2); signed median
residuals are -60 and +1,360. Empirical 10–90 residual interval coverage is
153/198 = 77.27% and 141/191 = 73.82%. Coverage is not guaranteed at 80%.
Rhythm adds no observed MAE improvement on these common subsets. Five broad
profiles per model have normal-performance training classifications and agreeing
heldout median residuals; local technical evidence can still remain Unknown.
No causal player weakness is inferred from model overprediction.

The original 25 review identities are excluded from independent validation.
The history's explicit ownerReview field and M0–M3 top lists are also assigned to
train. Current mandatory regressions are descriptive checks, not new acceptance
labels. Final holdout is family-isolated but not a new prospective player sample.

## Actual recommendation output

| Variant | High | Medium | Low | Insufficient | Stable actions | PB challenges |
|---|---:|---:|---:|---:|---:|---:|
| V1 Only | 0 | 1,073 | 62 | 304 | 378 | 14 |
| V2 Only | 0 | 1,028 | 31 | 380 | 0 | 0 |
| V1 + V2 | 582 | 522 | 38 | 297 | 378 | 217 |
| V1 + V2 + Cohort | 582 | 522 | 38 | 297 | 378 | 214 |
| Full Model | 577 | 527 | 38 | 297 | 378 | 215 |

V2 has no real stable estimate; its PB Q25 proxy cannot satisfy original B4 stable
evidence by itself. Full emits 20 stable and 20 challenge recommendations with
30 unique charts across the two lists. Each list is deduplicated by song family.
V1-only challenge stops at 14; V2-only returns none instead of relaxing B4.

Full vs V1+V2+Cohort changes 4 stable and 3 challenge targets. Cohort vs V1+V2
changes 3 stable and 3 challenge targets. Rhythm can both lower confidence for
unresolved negative evidence and authorize a cohort crossing when replicated
normal personal evidence is present. Two Full challenges cross Q25→Q75 with
High dual-model support and normal technical evidence. No other unsupported
crossing is executed. Exact changes and explanations are private owner material.

Historical Full had 1,358 Medium and 81 Low candidates. Neither new Top20 shares
a chart with its historical counterpart. Changed rankings and more differentiated
confidence are not proof of better recommendations. Frozen M0–M3 use 35 IPS and
historical Full uses 20 IPS; their semantics and training pools differ from R1.9.

## Initial owner review receipt

The owner reviewed the frozen output from candidate
`1a68dbc762c3bcb70b924fb9ca3599ca75bb624a` on 2026-11-30.
This receipt changes documentation only; scores, confidence, ranking and algorithms
remain frozen. Original delivery files and their hashes are preserved.

- Six focused cases: three Medium targets judged high (one clearly, two slightly);
  one High recommendation retained; two withholding decisions accepted.
- Thirty final recommendation rows: six named PB challenges judged slightly low;
  one further named song has a target-type ambiguity because the frozen sheet has
  a stable target and no PB challenge. Preserve the feedback without assigning it
  to an absent numerical challenge.
- The remaining 23 rows are broadly accepted based on the owner's collective
  statement. These are not 23 new individual attempt outcomes. No labels are
  assigned to historical or other-model comparison rows.

The owner describes the low targets as simple subdivision/compound patterns with
few complex transitions and non-high BPM. This is qualitative owner evidence,
not a newly verified parser measurement. It motivates checking structure-specific
calibration in both directions, not applying a universal score offset or equating
High evidence with an accurately positioned challenge target. No replacement
scores were provided and none have been invented.

The 36 annotated rows, exact feedback and target-type caveat are private in
`/var/tmp/taiko-bot-r19-20261130/owner-review-20261130/`.
The revised workbook retains nine columns and all original model values;
`qa-e9f66ac42a9a` verified these invariants and the unchanged source workbook.
If these feedback families inform later rule design, they must be treated as
review/regression data and excluded from independent future final validation.

## Verification evidence

All computation used the existing serialized memory-isolation QA wrapper.

- `qa-ab258abb1172`: 53 targeted tests, 0 failures/errors/guard violations.
- `qa-dd059690e3f5`: final nested family-isolated V1/V2 prediction replay.
- `qa-df6ad0603899`: final complete integration with verified extraction reuse.
- `qa-087431314f8b`: 1,439-candidate integration assertions, all source and
  implementation hashes, 2,172 executable actions, original frozen 80 actions,
  Core 20 IPS ceiling/tolerance, family deduplication, original B4 composition,
  target-PB mutation invariance and fit/select/calibration/holdout isolation.
- NEKOKUJIRA: 826 hits / 79 measures; both all hit times and all bar endpoints
  match the original R1.3 timeline within one microsecond.
- `qa-58bee57f6d9f`: final reports and workbook; exactly nine owner columns,
  blank owner evaluation cells, no formulas/debug JSON, frozen historical Full
  and M0–M3 comparison, six mandatory/control regressions.

The first integration validator was stopped after memory throttling. Its replacement
releases historical reports before loading current results and streams its output;
it passed under the original limits without changing algorithm results.
Earlier exploratory runs are retained privately but are not delivery evidence.

Private delivery: `/var/tmp/taiko-bot-r19-20261130/final-review/`.
The workbook has 30 final recommendation rows, 6 focused regression rows, 227
model-comparison rows, and 6 guidance rows. Owner PBs, detailed cases, rankings,
raw note sequences and neighbors are not committed to the repository.

Prediction quality remains pending because snapshot calibration and code checks
do not establish prospective PB target usefulness, repeated-play stability or
owner acceptance. The initial review above establishes partial acceptance and
remaining revision needs, not prospective prediction validation. No algorithm
revision or deployment follows automatically from this documentation update.
