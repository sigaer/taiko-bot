# Core 0.1.4rc1 candidate

This candidate starts from v0.1.2, retaining the Client models, pair/title
identity namespaces, parsing and numerical profiles. It includes the five
reviewed Correctness files from the Batch 2 Bot vendored tree. The center-only
0.1.3rc1 artifact is retained separately and is not overwritten.

Catalog Authority owns current regional eligibility. Core consumes the
precomputed `catalog.cnRelease`, `cnCurrentPlayable` and display projection;
raw/merged shelf fields cannot authorize the CN helper. Both Center and Client
install this same Core artifact. Pure unrestricted calls use `None`; an explicit
empty eligibility set rejects every candidate. Current host calls always supply
an Authority mask. The pure numerical engine retains its historical all-course
profile when unrestricted, instead of embedding a regional/course policy.

The 126 recommendation numerical oracles remain byte-for-byte unchanged.
Legacy empty-array inputs that meant unrestricted are explicitly passed as
`None`; explicit empty-mask rejection remains covered. The old raw/shelf
availability cases are negative controls under the new product decision.
Frozen pre-Authority Client presentation fixture profiles remain supported for
historical compatibility. A current Authority projection always takes priority
over their old ID and shelf rules; these profiles are not current CN ports.

Kinoko `2765-01-01` is classified as a manual import timestamp. It yields unknown
play recency, preserving the score values and all real-date behavior. No stored
player data is changed. Rating formulas and target scoring coefficients are
unchanged. The hosting Builder, immutable storage and five policy definitions
live in `taiko_bot.catalog`, outside the value-only Core boundary.

This is a local Release Candidate: no tag, push, release or deployment.
