#!/bin/bash
# Only an already populated isolated rehearsal. No acquisition, install, deployment or cleanup.
set -euo pipefail
test "${TAIKO_ALLOW_TEST_DB_MUTATION:?}" = 1
test "${DA2_TEST_DB:?}" = da2_offline_test
test -d "${DA2_TEST_SOCKET:?}/db"
bot=$(cd "$(dirname "$0")/../.." && pwd)
viewer=${DA2_VIEWER_ROOT:?Path to taiko_viewer}
export NODE_ENV=test TZ=Asia/Shanghai PYTHONDONTWRITEBYTECODE=1
export PYTHONPATH="$bot:$viewer/scripts:$bot/packages/taiko-application/src:$bot/packages/python-memory-runtime:${PYTHONPATH:-}"
cd "$bot"
: "${SNAPSHOT:?}" "${PORTFOLIO:?}" "${PRACTICE:?}" "${LEDGER:?}" "${ARCHIVE:?}" "${GROWTH_RUNTIME:?}"
: "${SCORE_SOURCE:?}" "${SCORE_DELTA:?}" "${CURRENT_RUNTIME:?}" "${CATALOG_RUNTIME:?}"
: "${DA2_EXPECT_V2_SHA256:?}" "${DA2_EXPECT_SONGS:?}" "${DA2_EXPECT_RATINGS:?}"
failed=0
check() {
  printf '\n== %s ==\n' "$1"
  shift
  if ! "$@";then failed=1;fi
}
check snapshot python3 -m da2.check_snapshot "$SNAPSHOT" --portfolio "$PORTFOLIO" --practice "$PRACTICE" --growth "$LEDGER" --viewer "$ARCHIVE"
verify_archive() {
  python3 -m da2_identity.archive_links "$ARCHIVE" | python3 -c '
import json,sys
checks=json.load(sys.stdin)
print(json.dumps(checks,sort_keys=True))
sys.exit(int(any(v["unmatched"] for v in checks.values())))'
}
check archive verify_archive
export TAIKO_DA2_RUN_ID="$GROWTH_RUNTIME"
growth_args=()
delivery_args=()
if test -n "${DELIVERY_DELTA:-}"; then
  growth_args=(--delivery-delta "$DELIVERY_DELTA")
  delivery_args=(--delta "$DELIVERY_DELTA")
fi
check growth python3 -m da2.check_growth --portfolio-run "$PORTFOLIO" --practice-run "$PRACTICE" --ledger-run "$LEDGER" "${growth_args[@]}"
check feedback python3 -m da2.replay_feedback "$PORTFOLIO"
check deliveries python3 -m da2.delivery_check "$PORTFOLIO" "$PRACTICE" "${delivery_args[@]}"
export TAIKO_DA2_RUN_ID="$CURRENT_RUNTIME"
verify_currents() {
  python3 -m da2.runtime_current_import "$SCORE_SOURCE" --delta "$SCORE_DELTA" --expected-sources "${SCORE_COUNT:?}" | python3 -c '
import json,sys,os
report=json.load(sys.stdin)
print(json.dumps(report,sort_keys=True))
sys.exit(int(report["sha256"]!=os.environ["SCORE_SHA256"]))'
}
check currents verify_currents
cd "$viewer"
export TAIKO_DA2_RUN_ID="$CATALOG_RUNTIME"
check viewer node --test tests/da2Rating.test.mjs tests/da2Published.test.mjs
exit "$failed"
