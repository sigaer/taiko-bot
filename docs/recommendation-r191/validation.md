# R1.9.1 final acceptance replay — 2026-11-30

**Code Validation Passed. Prediction Validation Pending. Real Recommendation
Review Pending. Owner Accepted / Rejected remains unset for the new output.**

The previous owner feedback is retained, including scoped high/low judgments,
accepted withholding decisions, one explicitly retained challenge and the broad
acceptance of 23 other displayed recommendations. Their exact private values
and comments are not committed to this repository.

## Bounded checks

- Actual local and remote starting HEAD:
  `2515954bce5ccd2d1d694d7cc31b9c58386d6b07`.
- `qa-33df1f3c90b5`: frozen evidence preparation; 2,404 R1.9 local interval error
  summaries reproduced within 1e-12, with no model refit or new chart extraction.
- `qa-b92d2800969b`: 52 targeted tests passed; 0 failures, errors or guard
  violations. Includes unchanged R1.9, frozen Core/M0 and original B4 tests.
- `qa-a65a0d8afafc`: all 1,439 candidates replayed. Checked 2,878 target slots
  against cohort positions and all 553 executable actions against Core 20 IPS
  reachability, original B4 and score ordering. No duplicate family in either
  Top20; original A-group composition checked.
- Both V2 stable fields remain null; original prediction, calibration, owner
  feedback, historical decision and ranking digests remain unchanged.
- `qa-b56d6b2b7ad6`: final nine-column workbook verified against report values,
  with original owner comments preserved and no formulas. Sheets contain 32 final
  recommendation rows, 13 focused cases, 30 previous recommendations and 6 notes.
- All 24 prior accepted/broadly accepted recommendations retain their values.
  The disputed negative-structure stable target is withheld; the existing low
  evidence regression remains withheld; the explicitly accepted challenge remains.
- Seven named simple-structure cases were checked: six challenge values rise by
  different amounts within existing personal constraints; one chart previously
  had no challenge and now gets a separately supported challenge. Existing High
  stable scores are retained.

## Actual results

| Item | R1.9 | R1.9.1 |
|---|---:|---:|
| High | 577 | 577 |
| Medium | 527 | 509 |
| Low | 38 | 56 |
| Insufficient | 297 | 297 |
| Executable stable targets | 378 | 240 |
| Executable PB challenges | 215 | 313 |

There are 167 stable-target changes and 160 challenge-target changes over the
entire candidate pool. Changes include additions/removals, not just score shifts.
These general rules apply beyond the focused cases; private JSON retains all
changes, and the owner report highlights the requested regressions. This is not
a universal score increment/decrement and is not a measured acceptance-rate gain.

Two executed challenges cross from PB<Q25 to target>Q75, both with the required
independent personal and local residual evidence. No unsupported crossing is
executed. Stable positions: 7 below Q25, 102 Q25–Q50, 114 Q50–Q75 and 17 above
Q75. Challenge positions: 43 Q25–Q50, 196 Q50–Q75 and 74 above Q75.

The point predictions and their original MAE are unchanged. This final target
policy has no new independent prospective validation. New owner approval is
pending even where evidence grades are High. Normal residual performance does
not prove technical mastery; a sparse negative pattern can justify withholding
a target without establishing a causal player weakness.

## Freeze

R1.3–R1.9 source and frozen outputs are preserved. This candidate remains offline;
no production default switch, deployment, main merge or Release. After delivery,
freeze R1.9 and stop algorithm expansion pending final Owner acceptance.
