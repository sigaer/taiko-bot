#!/usr/bin/env bash
# Local Center checkout. Each invocation uses the shared memory lock and private
# QA vault; the interpreter supplies installed adapter libraries only.
set -euo pipefail
cd "$(dirname "$0")/../.."
case "${1:-test}" in
    test) program=tests/makina/run_qa.py ;;
    audit) program=scripts/makina/check_r14.py ;;
    play) program=tests/makina/experience.py ;;
    *) echo 'Usage: qa.sh [test | audit | play [QQ command ...]]' >&2; exit 2 ;;
esac
if (( $# )); then shift; fi
exec flock -w 60 /run/lock/taiko-memory-qa.lock \
    /usr/bin/python3 /home/sigaer/taiko/taiko-forum/scripts/memory/qa_vault.py \
    --vault-root /var/tmp/taiko-makina-qa-vault -- \
    /opt/taiko-bot/current/bin/python -I -B "$program" "$@"
