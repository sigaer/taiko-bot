#!/bin/bash
set -euo pipefail
script=/opt/taiko-da2/publisher/production/catalog_refresh.py
runtime=/opt/taiko-da2/bot-env/bin/python
# The venv points into the base image. Use exactly the application package mounted by the worker.
bot=$(systemctl show taiko-da2@worker --property=BindReadOnlyPaths --value |
  tr ' ' '\n' | sed -n 's|:/opt/taiko-da2/runtime/bot:rbind$||p')
common=(--pipe --wait --quiet --collect -p ProtectHome=yes -p ProtectSystem=strict -p PrivateTmp=yes -p NoNewPrivileges=yes
 -p InaccessiblePaths=-/run/mysqld -p WorkingDirectory=/tmp -p RuntimeMaxSec=10min
 -p BindReadOnlyPaths="$bot:/opt/taiko-da2/runtime/bot" --setenv=TAIKO_OFFLINE_ROOT=/tmp/daily)
database=(-p SupplementaryGroups=taiko-db -p EnvironmentFile=/etc/taiko-da2/instance.env
 -p EnvironmentFile=/etc/taiko-da2/accepted-run.env -p EnvironmentFile=/etc/taiko-da2/internal.env
 --setenv=TAIKO_DA2_MODE=production --setenv=HOST=127.0.0.1)
case "${1:-}" in
  "") suffix= ;;
  donda) suffix=-donda ;;
  *) exit 64 ;;
esac
{
 systemd-run "${common[@]}" -p DynamicUser=yes --setenv=MIHOMO_PROXY=http://127.0.0.1:33233 -p InaccessiblePaths=-/run/taiko-da2-pg "$runtime" -IB "$script" "fetch$suffix"
 if [[ -z "$suffix" ]]; then
  systemd-run "${common[@]}" "${database[@]}" -p User=taiko-bot --setenv=TAIKO_DA2_SERVICE=bot \
   -p LoadCredentialEncrypted=da2-bot:/etc/credstore.encrypted/taiko-da2/da2-bot \
   -p LoadCredentialEncrypted=taiko-wahlap:/etc/credstore.encrypted/taiko-da2/taiko-wahlap "$runtime" -IB "$script" official
 fi
} |
systemd-run "${common[@]}" "${database[@]}" -p PrivateNetwork=yes -p User=taiko-worker --setenv=TAIKO_DA2_SERVICE=worker \
 --setenv=PATH=/opt/taiko-da2/runtime:/usr/bin:/bin \
 -p LoadCredentialEncrypted=da2-worker:/etc/credstore.encrypted/taiko-da2/da2-worker "$runtime" -IB "$script" "stage$suffix"
