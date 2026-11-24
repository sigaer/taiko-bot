# Sakura Taiko Core

Pure Python domain package, version `0.1.2`, contract `1.0` / package `0.1.0`.
The source lives in `core/`; distribution imports use `sakura_taiko_core`.

Models, text parsers, chart identity, Rating, six dimensions, candidate ranking,
target scoring and roll tolerance take explicit values. The caller supplies
catalogs, availability, duplicate identities, algorithm profile and clock.
There is no storage, networking, framework, authentication or message transport.

```python
from sakura_taiko_core.score.calculation import _compute_results_from_userdata_records
from sakura_taiko_core.rating.v1 import build_const_table

table = build_const_table(config["const_table"]["const_to_score"])
results = _compute_results_from_userdata_records(records, config, table)
```

Install the pinned `sakura-taiko-contract==0.1.0` wheel first, then this wheel.
HTML parsing additionally needs the `hiroba` extra. Hosts pin artifacts and
record their hashes; they must not load an arbitrary sibling checkout.

For repository tests use `tools/run_tests.py` through the host's bounded QA
runner. Golden fixtures contain synthetic inputs and frozen legacy outputs.
Generation tools read only pinned Git source and inject synthetic adapters;
they are development tooling and are not part of the installed runtime.

`v2-center-20261010` and `v2-client-20261010` preserve their audited numerical
differences. `recommendation.center` and `.client` preserve the existing target
strategies. A future semantics change requires a new explicit profile.

The Phase 3 maintenance release adds estimator/forecast, scoreline datasets,
duplicate groups, progress catalogs, dojo normalization and remaining chart
analysis kernels. Storage reads, loaded timestamps, calendars and grade names
are supplied by the host. A host may inject its memoized v2 pure calculator;
cache admission and memory budgets remain outside Core.

Phase 4 aligns the client with the same numerical kernel. Explicit client
profiles preserve its Hiroba model shapes, visibility scope, rating-pair
identity, progress chart policy and scoreline dataset/request behavior.
`ClientSongStats` preserves the client fields; center `SongStats` keeps its
accuracy field. The host supplies each score's capture timestamp, and may
provide a sequence when legacy parsing captured records separately.

The client pins `0.1.2`; the deployed center remains pinned to `0.1.1` until
its own consumer gate is verified. Private-repository installation requires
authorized read access, or matching contract/Core wheels from the maintainer.

Consumer changes and their command/output compatibility gates are performed
in Phase 3 onward. A package gate does not certify a production consumer.
Rollback uses the consumer's preceding release and pinned package artifact.
