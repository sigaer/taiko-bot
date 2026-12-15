#!/bin/bash
set -euo pipefail
runtime=/opt/taiko-da2/bot-env/bin/python
bot=$(systemctl show taiko-da2@worker --property=BindReadOnlyPaths --value |
  tr ' ' '\n' | sed -n 's|:/opt/taiko-da2/final-1214/bot:rbind$||p')
common=(--pipe --wait --quiet --collect -p ProtectHome=yes -p ProtectSystem=strict -p PrivateTmp=yes
 -p NoNewPrivileges=yes -p InaccessiblePaths=-/run/mysqld -p WorkingDirectory=/tmp
 -p BindReadOnlyPaths="$bot:/opt/taiko-da2/final-1214/bot" --setenv=TAIKO_OFFLINE_ROOT=/tmp/daily)
worker=(-p User=taiko-worker -p PrivateNetwork=yes -p SupplementaryGroups=taiko-db
 -p EnvironmentFile=/etc/taiko-da2/instance.env -p EnvironmentFile=/etc/taiko-da2/accepted-run.env
 -p EnvironmentFile=/etc/taiko-da2/internal.env --setenv=TAIKO_DA2_MODE=production
 --setenv=HOST=127.0.0.1 --setenv=TAIKO_DA2_SERVICE=worker
 -p LoadCredentialEncrypted=da2-worker:/etc/credstore.encrypted/taiko-da2/da2-worker)
publish_public() {
 systemd-run "${common[@]}" "${worker[@]}" "$runtime" -IB -m da2.catalog_auxiliary "$@"
}
case "${1:-}" in
  rating|scores)
    publish_public "$1" project |
      systemd-run "${common[@]}" -p DynamicUser=yes -p InaccessiblePaths=-/run/taiko-da2-pg \
      "$runtime" -IB -m da2.catalog_auxiliary "$1" collect |
      publish_public "$1" commit ;;
  images) publish_public images project ;;
  *) exit 64 ;;
esac
