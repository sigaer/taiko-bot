# Wahlap Catalog Authority candidate

The only national release authority is the complete Wahlap
`/api/user/all/songs` response. The updater uses bounded pagination, preserves
exact response bytes privately, and produces immutable snapshots through
`taiko_bot.catalog`. Metadata imports, TJA resources and old shelf fields do
not determine CN availability. They remain separate metadata inputs.

Configure `TAIKO_CATALOG_ROOT` explicitly. Viewer and the central Bot must use
the same catalog root; remote Bots receive the Builder's policy results using
the public manifest's `catalog` entry and `/api/taiko/catalog?revision=...`.
Remote consumers verify the transport hash and activate a local immutable copy;
they do not rebuild national eligibility. `/health` reports the active revision,
policy version and actual last-use versions captured by consumer scopes.

The five policy definitions live only in `catalog/policies.py`. Core, Application
and Node adapters query their precomputed outputs. CN membership, offered
difficulty metadata, chart existence, raw file availability and parser features
are separate fields. The API has no independent chart release/entitlement field.
The legacy numeric shelf projection is for display buckets; a non-CN source
bucket never authorizes a CN chart. Historical scores, including unresolved IDs,
are preserved independently of current playability.

Every HTTP request and each of the 120 registered Bot handlers captures a
generation lazily. Non-catalog commands do not require a snapshot. Python child
processes receive the exact request revision. The wrapper preserves NoneBot's
typed dependency signature. Catalog/index cache keys use revisions; legacy
Client scoreline preparation uses an in-memory revisioned projection rather
than rebuilding a catalog file during reads.

Failed/incomplete fetches update health to stale and preserve `active.json`.
No raw/merged/rating/ESE/OurTaiko fallback exists. With no verified snapshot,
current CN eligibility is unavailable; historical score bytes stay intact.
Missing or changed TJA files invalidate only their analysis sidecar features.
The `songs/chart_feature_coverage.json` sidecar is optional: missing coverage
cannot stop catalog construction or the existing model-based recommendations.

Use the explicit Builder CLI with frozen `--pages`, `--metadata`, `--rating`,
`--scoreline`, `--aliases`, `--coverage`, and an owned `--output` root. Installation
does not activate automatically; `--activate` is explicit. Immutable revisions
are never hardlinked to writable projections. `catalog.storage.rollback` only
switches the activation pointer to a verified compatible revision. Source
evidence and prior revisions are retained; no automatic pruning is introduced.

Core 0.1.4rc1 includes both Center and Client interfaces; Application 0.10.0rc1
and Bot 0.27.0rc3 pin that same Core. Numerical rating/target formulas are retained.
The vendored development mirror matches the independent Core candidate; real
acceptance uses installed wheels with isolated Python imports, never that mirror.

No production activation, release, push, deployment, score mutation, Publication
recovery or Measurement backfill was performed for this candidate. The retained
Batch 2 candidates remain unchanged. Final reports and evidence are in the
Viewer candidate's `docs/wahlap-authority-b21-20261124/`.
