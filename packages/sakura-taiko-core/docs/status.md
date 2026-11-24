# Core v0.1 Phase 2

2026-10-10 Asia/Shanghai. Precondition: Viewer Phase 0 `eabc6f7`, Phase 1 `cc1e3cb`, both pushed. Contract v1.0 / package 0.1.0.

| Step | Status | Evidence |
| --- | --- | --- |
| 1 Models | PASS | Player/User/Binding/Song/Chart/Score contract types; exact legacy numerical dataclasses; model tests |
| 2 Parsers | PASS | text-only TJA（7 组旧结果）、Hiroba profile/list/detail/achievement/normalize，clock 显式注入；score contract read roundtrip |
| 3 Rating / six dimensions | PASS | v1 A/B、252 聚合 Golden；v2 两 profile 168 组边界 Golden、record policy/DF exception、144 聚合与显式 full-score references；dependency boundary test |
| 4 Recommendation | PASS | 126 候选/评分/顺序 Golden、60 两端目标策略、96 连打/特殊气球/目标容错；显式 availability、clock |

Overall Gate 2: PASS (2026-10-11). This standalone source repository is not used by production yet. The user supplied `https://github.com/sigaer/sakura-taiko-core`; model/parser/calculation commits `5044daf` / `0e41ab2` / `8d14f5b` were pushed to origin/main. Runtime imports must be value-only; development tools/tests may read synthetic fixtures and source manifests. No SQL, filesystem, HTTP framework, QQ, NoneBot, or Viewer UI in Core. Isolated installed-wheel tests: 15/15 PASS; evidence: `phase2-validation.json`.

Golden generation extracts only allowlisted pure functions/classes from the legacy source baselines. Synthetic inputs provide model/catalog, duplicate identities, availability and fixed clock. v2-client retains its original low-accuracy/overcount/DF policy; center retains threshold/exception guards. Missing-chart console diagnostics stay with host adapters. No personal records are fixtures.

Phase 3 will integrate pinned artifacts into Sakura adapters and continue extracting the remaining mixed orchestration, including the estimator. This gate validates the required v0.1 models/parser/calculation/recommendation kernel; it does not claim that consumers have stopped owning their old implementations. The pre-migration Git baselines remain the rollback oracles.

## Phase 3 package maintenance — 0.1.1

2026-10-11. Remaining value kernels are extracted from the same pinned center
baseline: estimator/forecast and target selection, scoreline building/lookup,
identity/availability/progress/position/matching, TJA analysis/mapping, title
catalogs, CSV dataset parsing, dojo and point calculations. Core receives
explicit catalogs, names, duplicate identities and clocks. No authentication
helper is extracted. The existing center and client calculation profiles stay
unchanged. The v2 host memoization hook computes through the same pure kernel.

New outputs are frozen in `tests/fixtures/center-services.json`, with pinned
source provenance and synthetic input only. Independent installed-wheel
validation is recorded in `phase3-package-validation.json`. The Sakura source,
runtime restart and adapter reconnection gate is tracked in the Viewer execution
ledger; package validation alone does not mark Phase 3 PASS.
