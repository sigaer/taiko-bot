#!/usr/bin/env bash
# Local checkout. The interpreter supplies installed adapter libraries only.
set -euo pipefail
cd "$(dirname "$0")/../.."
case "${1:-test}" in
    test) program=tests/makina/run_qa.py ;;
    play) program=tests/makina/experience.py ;;
    play-r2) program=tests/makina/experience_r2.py ;;
    *) echo 'Usage: qa.sh [test | play | play-r2 [--interactive | QQ command ...]]' >&2; exit 2 ;;
esac
if (( $# )); then shift; fi
unset TAIKO_DA2_RUN_ID TAIKO_DA2_MODE TAIKO_CENTER_ROOT TAIKO_USERDATA_DIR TAIKO_R21_STATE TAIKO_MAKINA_STATE
exec \
    /usr/bin/python3 /home/sigaer/taiko/taiko-forum/scripts/memory/qa_vault.py \
    --vault-root "${MAKINA_QA_VAULT:-/var/tmp/taiko-makina-qa-vault}" -- \
    "${MAKINA_QA_PYTHON:-/opt/taiko-bot/current/bin/python}" -I -B "$program" "$@"
