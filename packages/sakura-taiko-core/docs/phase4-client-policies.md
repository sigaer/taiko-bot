# Phase 4 — client policy extraction

Package Gate: `CORE_PACKAGE_PASS`. Core `0.1.2`; contract package `0.1.0` / schema `1.0`.
The installed-wheel evidence is [phase4-package-validation.json](phase4-package-validation.json).
Consumer Gate is recorded in the client and Viewer execution ledger after installation/regression/push.

1. Freeze client source `46c8646847f8d642b53043b6123d8763e26c0a16` and synthetic outputs.
2. Share v1/v2 arithmetic, dimension kernels, identity helpers, recommendation scoring and numerical models.
3. Preserve distinct client policies with explicit values/profiles:
   - Hiroba client profile has no region or per-chart crowns; preserve the old silver selector and played-crown interpretation.
   - Public visibility hides `1429`, double-play title prefixes, the frozen deleted-ID overrides and deleted shelf flags.
   - v1 rating/recommendation uses pair-index identity and the legacy exact-title/difficulty signature grouping; v2/target uses general title identity.
   - Client `SongStats` retains its 13 fields. Center `SongStats` retains accuracy.
   - Client CSV rows retain tolerant conversion and existing difficulty/title filters.
   - Progress uses active IDs; position returns no result for invisible songs.
   - Client scoreline dataset/request keeps its existing sources, normalization and labels.
4. Run the original 23 Core tests plus six client service Golden groups: 29/29 PASS against the installed wheel.
   Additional coverage contains 86 client input cases across visibility, rating, candidates, parser, scoreline, progress, position, target selection and CSV.

All production clock/storage/HTTP/SQL/framework decisions remain host-owned.
The dependency-boundary test scans every runtime module (52 Python modules); no forbidden IO or framework dependency.
The extraction manifest records each selected legacy symbol/hash; generation reads pinned Git text and synthetic adapters only.
Shared modules additionally contain the manually reviewed profile extensions; older phase generation tools are baseline extraction tools, not release regeneration commands.

Center `0.1.1` remains deployed and pinned. Its existing Golden outputs all pass with the new package defaults, but this does not authorize upgrading its production dependency.
Rollback restores the previous client revision and dependency environment; there are no schema/data mutations in this phase.
