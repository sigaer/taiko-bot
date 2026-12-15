#!/bin/bash
# Use the worker's installed Bot package without changing the shared publisher.
set -euo pipefail
cd "$(dirname "$0")"
bot=$(systemctl show taiko-da2@worker -p BindReadOnlyPaths --value |
  tr ' ' '\n' | sed -n 's|:/opt/taiko-da2/final-1214/bot:rbind$||p')
test -f "$bot/taiko_bot/services/viewer_bridge.py"
unit=/etc/systemd/system/taiko-da2-loopback
install -Dm644 listen.py /opt/taiko-da2/loopback/listen.py
install -m644 taiko-da2-loopback@.service taiko-da2-loopback@{sync,worker}.socket /etc/systemd/system/
install -Dm644 bridge.conf "$unit@worker.service.d/bridge.conf"
install -d "$unit@.service.d"
printf '[Service]\nBindReadOnlyPaths=%s:/opt/taiko-da2/final-1214/bot\n' "$bot" > "$unit@.service.d/worker.conf"
systemctl daemon-reload
systemctl enable --now taiko-da2-loopback@{worker,sync}.socket
systemctl try-restart taiko-da2-loopback@{worker,sync}.service
