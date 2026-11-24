# B — Catalog Availability

Native B supplied policy and review; lead performed edits/QA because child tools were unavailable. Baseline Bot 38a47d8. Shared client adapter was integrated sequentially with A's mapper.

Confirmed problems: zero/unknown shelf states accepted; raw missing fell back to enriched merged data; empty filter sets disabled filtering; client ordinary/target paths lacked chart-level CN authority; old played aliases could replace an available output ID; early dedup could hide a valid row; title fallback overwrote known stable groups.

Candidate fixes: Core chart/availability uses shelf 0 or "0" (not bool), positive finite levels in both raw and merged; missing raw produces no mask. Both host loaders report missing/corrupt authority. Core candidate paths distinguish None from empty, intersect constraints and preserve available output identity; client entries now use chart-level masks. No ranking formula, real score, database or data-file modifications.

Tests: tests/correctness/catalog.py plus A runner, combined source Core: 12 unittest methods PASS. Covers all seven dimensions, empty constraints, missing/zero/invalid levels, unavailable raw, aliases, independent difficulties, stable identity and invalid duplicate order. Synthetic data only. Evidence: `/var/tmp/taiko-correctness-20261124/evidence/ab-source.log`.

Production compatibility gate: FAIL with unmodified installed Core 0.1.1, 22 failing assertions/subtests across the same suite (A dimensions remain passing). Evidence `ab-installed.log`. Source fixes do not retrofit that installed artifact. Do not change center's 0.1.1 pin to 0.1.2 without separate algorithm/profile validation. Requires a reviewed patched center Core artifact and release-source decision before deployment; this batch does not release or deploy.

Lead integration follow-up: the strictly limited center backport patch (not wholesale 0.1.2 replacement) passes 12 contract methods and 76 Python tests/4 existing private-fixture skips on a scratch copy of installed Core0.1.1, evidence qa-ddd4e7529cd3. Real catalog authority count is1387 oni/ura. Original installed Core and dependency pins remain unchanged; artifact/version gate remains.
