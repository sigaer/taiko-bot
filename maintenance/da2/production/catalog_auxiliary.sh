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
mirror() {
 local options=()
 case "$1" in
   audio)
     options+=(-p BindReadOnlyPaths=/home/sigaer/git/tja2audio:/run/taiko-daily/tja2audio
       --setenv=TAIKO_TJA2AUDIO=/run/taiko-daily/tja2audio) ;;
   chart-mirror)
     options+=(-p BindReadOnlyPaths=/home/sigaer/taiko/assets/fumens:/run/taiko-daily/fumens) ;;
 esac
 systemd-run "${common[@]}" "${options[@]}" -p User=taiko-worker -p InaccessiblePaths=-/run/taiko-da2-pg \
  --setenv=HOME=/tmp -p LoadCredential=ossutil:/root/.ossutilconfig \
  "$runtime" -IB -m da2.catalog_mirrors "$1" --publish
}
case "${1:-}" in
  rating|scores)
    publish_public "$1" project |
      systemd-run "${common[@]}" -p DynamicUser=yes --setenv=MIHOMO_PROXY=http://127.0.0.1:33233 -p InaccessiblePaths=-/run/taiko-da2-pg \
      "$runtime" -IB -m da2.catalog_auxiliary "$1" collect |
      publish_public "$1" commit ;;
  images) publish_public images project ;;
  audio) publish_public audio project | mirror audio | publish_public audio commit ;;
  song-mirror|branch-mirror|v1-mirror) publish_public "$1" project | mirror "$1" ;;
  chart-mirror) mirror "$1" ;;
  *) exit 64 ;;
esac
