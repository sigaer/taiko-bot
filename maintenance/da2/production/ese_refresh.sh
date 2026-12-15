#!/bin/bash
set -euo pipefail
script=/opt/taiko-da2/publisher/production/ese_refresh.py
state=/opt/taiko-da2/ese-published
install -d -m755 "$state"
install -d -m700 "$state/retained"
common=(--pipe --wait --quiet --collect -p ProtectHome=yes -p ProtectSystem=strict -p PrivateTmp=yes
 -p NoNewPrivileges=yes -p InaccessiblePaths=-/run/mysqld -p InaccessiblePaths=-/run/taiko-da2-pg
 -p WorkingDirectory=/tmp --setenv=HOME=/tmp --setenv=GIT_TERMINAL_PROMPT=0)
systemd-run "${common[@]}" --setenv=MIHOMO_PROXY=http://127.0.0.1:33233 -p User=taiko-worker -p StateDirectory=taiko-da2-ese \
 /usr/bin/python3 -IB "$script" fetch |
systemd-run "${common[@]}" -p PrivateNetwork=yes -p CapabilityBoundingSet=CAP_CHOWN \
 -p ReadWritePaths="$state" -p ReadWritePaths=/opt/taiko-da2/final-1214/charts/ese \
 /usr/bin/python3 -IB "$script" install
