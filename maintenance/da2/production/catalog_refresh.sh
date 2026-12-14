#!/bin/bash
set -euo pipefail
script=/opt/taiko-da2/publisher/production/catalog_refresh.py
runtime=/opt/taiko-da2/bot-env/bin/python
common=(--pipe --wait --quiet --collect -p ProtectHome=yes -p ProtectSystem=strict -p PrivateTmp=yes -p NoNewPrivileges=yes -p InaccessiblePaths=-/run/mysqld -p WorkingDirectory=/tmp -p RuntimeMaxSec=10min)
systemd-run "${common[@]}" -p DynamicUser=yes -p InaccessiblePaths=-/run/taiko-da2-pg "$runtime" -IB "$script" fetch |
systemd-run "${common[@]}" -p PrivateNetwork=yes -p User=taiko-worker -p SupplementaryGroups=taiko-db \
 -p EnvironmentFile=/etc/taiko-da2/instance.env -p EnvironmentFile=/etc/taiko-da2/accepted-run.env \
 -p EnvironmentFile=/etc/taiko-da2/internal.env --setenv=TAIKO_DA2_MODE=production --setenv=TAIKO_DA2_SERVICE=worker --setenv=HOST=127.0.0.1 \
 -p LoadCredentialEncrypted=da2-worker:/etc/credstore.encrypted/taiko-da2/da2-worker "$runtime" -IB "$script" stage
