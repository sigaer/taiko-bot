# BOT-R1.9 Unified Player–Chart Intelligence

This is an offline candidate on `candidate/bot-r1-algorithm-optimization`, based on
`8180b20b15395356a46a1d071cae33b2b5c40f74`. No production default, original predictor,
M0/R1.3–R1.8 output, Viewer, DB, Publication, resource catalog or deployment changes.
Initial owner review has been received: partial acceptance with revisions required.
Prediction validation and acceptance of the remaining revisions remain pending;
passing code checks is not algorithm acceptance. The owner workbook and feedback
are private. See `validation.md` for the aggregate review receipt.

## Implementation

- `rhythm_features_r19`: exact mapped candidate paths, existing Core parser and
  R1.8 timeline; five explicit extraction outcomes. Retains real onsets, Fraction
  beat positions, meter, BPM/DELAY, subdivisions, color sequences, run lengths,
  repeated motifs, local windows and continuous features in private JSONL gzip.
- `chart_identity_r19`: transitive union of Core aliases and exact successful
  hit-timeline duplicates before splitting. Partial/unparsed sheets cannot supply
  verified structural identity or rhythm-profile evidence.
- `prediction_r19`: unchanged V1 Core calculation and independent V2 calculation
  with explicit allowed training families. Fixed 20 IPS. V1 profiles, rating rows,
  history neighbors and all same-song courses exclude the target family. V2 uses
  the same permitted player snapshot and family partition. Its stable field is
  explicitly null; the cross-chart PB Q25 remains a separate `stablePBProxy`.
- `residual_r19`: general calibration independent of rhythm availability. All
  corrections and empirical intervals are model-specific; no V1/V2 score average.
- `personal_rhythm_r19`: actual-feature distance, unrestricted difficulty/stars,
  independent family observations and model-specific adjusted residual profiles.
  Negative residuals mean overprediction, not a causal technical weakness. A
  single song cannot establish a profile. Unreplicated multi-family negative
  evidence prevents High without pretending it proves a player deficit.
- `cohort_confidence_r19`: frozen R1.7.2 count, ESS, quartiles and IQR; explicit PB,
  stable and challenge positions. ESS is evidence quality, never personal success
  probability. Empirical residual quality, model intervals, rhythm, cohort and
  scoring status remain separate components.
- `target_engine_r19`: selects one model by independent local error support;
  stable retains V1 semantics. Disjoint intervals suppress a PB challenge.
  Conservative values come from that model's calibrated interval, never Q50 or
  mechanically `min(V1,V2)`. Challenges must exceed the stable target. Cohort
  Q25→Q75 crossings require dual strong evidence and positive technical support.
- `ranking_r19`: confidence, out-of-sample error bands, model agreement, rhythm,
  cohort, improvement relative to error and scoring headroom, then difficulty
  diversity and family deduplication. Stable/challenge lists stay separate. The
  original B4 gate and A-group composition are unchanged. V2-only has no executable
  target without B4's real stable evidence; Full can use a V2 target only when
  independent original V1 evidence also passes B4 for that exact target.

## Evaluation separation

Family-hash split: 60% train, 20% external validation, 20% final holdout. The original
25 historical review identities, the historical `ownerReview` field and M0–M3 top lists
are conservatively assigned to train. Their acceptance/rejection labels are never
used as independent outcomes. Final holdout excludes these explicitly identified
review families; this does not mean the charts never appeared in historical full
candidate predictions. The current focused regressions are not new independent
owner acceptance labels. This is not a random sample of every owner song.

Training targets exclude an entire outer training fold. Within each permitted
outer training context, assign fit/selection/calibration families **before base
prediction**. Only fit families enter base models. Fit residuals are three-fold
OOF; selection/calibration/outer-target predictions use the entire fit subset.
Selection compares identity, global median and local 12/24/48-family corrections
using family-median absolute normalized error. Calibration then constructs error
intervals and median/Q75 quality thresholds. It is not itself a final evaluation.
The base model is not refitted to include selection/calibration labels afterward.

Both external validation and final holdout are assessed separately on the frozen
procedure. Report raw full coverage and raw/calibrated **common** coverage. The
calibration has finite-sample and training-size-transfer limitations; empirical
10–90 residual intervals are not guaranteed predictive coverage or future-attempt
probabilities. Stable estimates cannot be calibrated as repeated-play stability
from PB snapshots alone. General and rhythm residuals use actual PB minus PB
prediction, normalized to the shared 20 IPS Core reference.

Six-dimensional controls use Core requirements at fixed 98% reference accuracy,
not raw density/constants mislabeled as dimensions or target-PB-dependent demand.
Continuous matching uses training IQR scales and measured reference-distance
envelopes instead of requiring every dimension to pass a fixed 25% tolerance.
Raw sequence features remain available beyond the five descriptive group labels.

## Reproduction

Use the existing memory wrapper for **every** Python invocation below; it serializes
QA/build work. Use `/opt/taiko-bot/current/bin/python -I` for computation and the
existing `/var/tmp/taiko-r18-excel-venv/bin/python -I` for the workbook. Do not add
openpyxl to production dependencies. All output directories must be new private
paths outside source/business trees. CLI names below are relative to
`scripts/recommendation_pilot/`.

```text
run_qa.py --r19-only
extract_rhythm_r19.py --pb-report R173/pb-comparison.json --mapping DATA/songs/song_id2tjapath.json --tja-root ESE_ROOT --output RHYTHM
index_rhythm_r19.py --report RHYTHM/rhythm.json --output PRIVATE/chart-identities.json
predict_r19.py --pb-report R173/pb-comparison.json --cohort-report R172/comparison.json --historical R18/comparison.json --review-history R171/comparison.json --duplicate-audit PRIVATE/chart-identities.json --center DATA --v2-dataset DATA/songs/constants_id_v2.csv --output PREDICTIONS
evaluate_r19.py --predictions PREDICTIONS/predictions.json --pb-report R173/pb-comparison.json --historical R18/comparison.json --mapping DATA/songs/song_id2tjapath.json --tja-root ESE_ROOT --rhythm-cache RHYTHM/rhythm.json --output REVIEW
validate_r19.py --report REVIEW/comparison.json --predictions PREDICTIONS/predictions.json --prior R173/pb-comparison.json --historical R18/comparison.json --qa PASSED_QA_EVIDENCE_DIR --tja-root ESE_ROOT
export_excel_r19.py --report REVIEW/comparison.json --output REVIEW/BOT-R1.9_精简验收.xlsx
```

Example wrapper prefix:
`bash /home/sigaer/taiko/taiko-forum/scripts/memory/run_qa.sh`.
The prediction CLI leases only the already-authorized immutable owner Publication,
verifies it before and after, and never copies raw player records. Downstream steps
consume derived artifacts only. The cohort artifact is reused and hash-bound;
no population scan/export is performed. The source extractor follows only the
supplied PB candidate mappings, with a per-file 2 MiB limit; no recursive catalog
scan. A cached extraction is verified against mapping, snapshot and every source.

Public docs contain aggregate validation only. Owner PBs, workbook, ranking, exact
neighbors, local TJA structures and full evidence are in
`/var/tmp/taiko-bot-r19-20261130/final-review/` and sibling private prediction files.
Workbook has nine owner-facing fields; hashes/logs/debug JSON remain private.

The request's `song:954:course:5` resolves to Central Dogma Pt.1 in the pinned
catalog. 彁 Ura Oni is `song:993:course:5`, confirmed by its historical 772000/862300
values; both are retained in the detailed private regression report. Those two
historical values are V1 stable and V2 PB proxy respectively, not equivalent PB
predictions. NEKOKUJIRA likewise distinguishes 974000 stable from 950400 PB proxy.

The requested parallel agents lacked tool access. Lead performed implementation;
a text-only independent agent review identified and helped correct indirect
selection/calibration label dependency. No parallel implementation is claimed.
After candidate push and owner material delivery, stop; do not deploy or expand
research without a subsequent request.
