# R1.4 Rating coordinate mapping

The authority remains Bot Core V1. `rating_mapping_r14.py` calls existing Core; it does not introduce a second Rating formula or change production Rating.

## Verified source chain

Agent research revision is `1581c0fec9cdb995fc7fa31579897667b15bcc78`. Its [R4 README](https://github.com/sigaer/taiko-agent/blob/1581c0fec9cdb995fc7fa31579897667b15bcc78/experiments/r4-multi-user-recommendation/README.md) pins Bot `38a47d882a48883cda91ca27f778adfd8ddb2ef9`. Compared with R1.3 parent `ac96cbaec8b01b86df8b0d60bcff154eb30da9fb`, these files have no differences:

- `packages/sakura-taiko-core/core/rating/v1.py`
- `packages/sakura-taiko-core/core/score/calculation.py`
- `packages/sakura-taiko-core/core/chart/catalog.py`

The exact [owner cohort producer](https://github.com/sigaer/taiko-agent/blob/1581c0fec9cdb995fc7fa31579897667b15bcc78/experiments/r4.4-shadow-integration-recommendation-validation/candidate_benchmark/owner_reference.py), blob `f5ccac70d3f40e4d5de7c036739b7acbf012f432`, invokes `_compute_results_from_userdata_records(..., collapse_duplicate_versions=False)` and `aggregate_topN_value(..., 'AI_rating', 20)`. R5.1.3 `diagnose.py` verifies the frozen peer artifact; `run.py` exports its same center and quantiles.

## Formula and selection

Core uses comprehensive accuracy `(great + 0.5 * good) / notes`, clamped to [0,1], with values below .75 mapped to zero; a recorded DF overrides accuracy to 1. `calc_y` applies its existing piecewise curve and high-end normalization to 15.5. `lookup_const_score` interpolates the supplied constant table. Existing `compute_P`, `compute_Q`, `compute_AI` combine these inputs. Courses below 4 are excluded from this Rating computation. Song versions remain separate, as in the producer call.

AI values sort descending and retain Top20. Rank weights are .4/5 for positions 1–5, .3/5 for 6–10, .2/6 for 11–16, .1/4 for 17–20; fewer entries renormalize weights. **The final aggregate is the Top20 median with existing top-value compensation, not simply that weighted mean.** For AI, compensation parameters are full median 15.270459, full average 15.299638, threshold 14.58, maximum 15.5. Below the threshold the result is the median. The module delegates all arithmetic to Core.

Equal code does not establish equal constant inputs. Agent's [resource audit](https://github.com/sigaer/taiko-agent/blob/1581c0fec9cdb995fc7fa31579897667b15bcc78/docs/R3_RESOURCE_AND_PLAYER_DATA_AUDIT.md) records a locally supplied `rating_structured_with_ids.json`. `shared.py` checks that static file against the private R3 handoff manifest. Matching its constants to Bot requires verified bytes or a deterministic comparison of the rating-relevant fields. A filename, close scalar Rating, or matching API name is insufficient. The mapping API requires this separate evidence.

## Kernel and duplicate handling

The producer uses fixed bandwidth 1.0 and compact quadratic weight `1 - (abs(r-center)/bandwidth)**2`, with strictly positive support `abs(r-center) < bandwidth`. The exported `range` contains observation timestamps; it is not a Rating range. This package contains one center, not a Rating grid.

For each non-owner account the producer selects its latest eligible explicit full snapshot strictly before the owner cutoff. Conflicting different hashes at the same latest timestamp exclude the account. Repeated song/course keys are excluded. The downstream `facts` function excludes physical chart identity collisions and requires positive observed PB, positive cumulative stage count, and valid judgment totals. Thus same-chart sample `n` is independent accounts, not plays. Missing exported chart rows are unknown, not zero scores or proof of no play.

## Query policy and limits

`map_rating_query` returns exact eligibility only when the artifact passes integrity, formula/definition and constants agree, bandwidth is supported, and query center matches to numerical tolerance 1e-9.

An optional experiment allows `nearby_source_reference` when center drift is at most .1 times bandwidth. This is a declared experimental selection bound. It preserves the actual source center and observed quantiles unchanged, sets `queryMatched=False`, and does not claim interpolation or reweighting. It cannot relax missing constants evidence. Being inside the wider kernel support alone does not allow use at a new query center.

A single center cannot identify a score-versus-Rating curve or the Rating distribution of players achieving a target. No new center, interval, confidence bound, or target-attainer Rating is invented by this mapping.

## Local legacy constant replay

The local source checkout's older constant file is bound to its existing Viewer manifest (SHA-256 `5eb271cbe68a9b0d3df2bf3f8c86f51368fa1aec7ff60f336e2611890a1f6379`). Comparing this file with the current authority finds 1,456 shared chart keys, 67 additions, 721 changed chart score constants and three changed note counts; the constant-to-score conversion table is unchanged. These are static catalog comparisons, not new chart parsing or peer data imports.

On the authorized review input, recomputing Core Rating with that legacy file exactly reproduces the exported center. The current authority gives a different coordinate. The other two bounded archive candidates do not reproduce the center. This supports a useful candidate mapping, but neither a matching scalar nor a local manifest proves the file was inside the producer's frozen input archive. The personal snapshot bytes also do not equal the producer snapshot digest.

`estimate_legacy_coordinate` therefore checks the local manifest's file size and digest, runs unchanged Core against both supplied constant revisions on the same authorized records, and requires exact center reproduction. It emits **estimated_coordinate**, never exact equivalence. The result includes the source/current configuration digests, input-record digest, local manifest digest, per-chart constant change counts, and the range of actual paired per-chart Rating differences for that personal input. That range is not a population uncertainty bound.

The legacy configuration digest hashes original file bytes. Current configuration, input records and manifest digests hash canonical JSON (`sort_keys=True`, compact separators, UTF-8); they must not be mistaken for original file byte digests. Real replay supplies the same existing Core identity/default maps for both configurations.

The source quantiles remain real observed aggregate statistics at their original center. Only attribution of the candidate legacy coordinate to the producer input is estimated. Peer ratings and kernel weights are not recomputed. This path cannot be transferred as a constant offset to other players; it must repeat the same-input Core comparison. It neither fits a new Rating formula nor estimates a missing score distribution.
