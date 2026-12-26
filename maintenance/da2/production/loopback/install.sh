#!/bin/bash
# Use the worker's installed Bot package without changing the shared publisher.
set -euo pipefail
cd "$(dirname "$0")"
bot=$(systemctl show taiko-da2@worker -p BindReadOnlyPaths --value |
  tr ' ' '\n' | sed -n 's|:/opt/taiko-da2/runtime/bot:rbind$||p')
test -f "$bot/taiko_bot/services/viewer_bridge.py"
unit=/etc/systemd/system/taiko-da2-loopback
changed=0
mount="[Service]
BindReadOnlyPaths=$bot:/opt/taiko-da2/runtime/bot"
cmp -s listen.py /opt/taiko-da2/loopback/listen.py &&
  cmp -s taiko-da2-loopback@.service "$unit@.service" &&
  cmp -s bridge.conf "$unit@worker.service.d/bridge.conf" &&
  cmp -s <(echo "$mount") "$unit@.service.d/worker.conf" || changed=1
install -Dm644 listen.py /opt/taiko-da2/loopback/listen.py
install -m644 taiko-da2-loopback@.service taiko-da2-loopback@{sync,worker}.socket /etc/systemd/system/
install -Dm644 bridge.conf "$unit@worker.service.d/bridge.conf"
install -d "$unit@.service.d"
echo "$mount" > "$unit@.service.d/worker.conf"
systemctl daemon-reload
systemctl enable --now taiko-da2-loopback@{worker,sync}.socket
if ((changed)) || [[ ${TAIKO_DA2_COLD:-0} == 1 ]]; then
  systemctl try-restart taiko-da2-loopback@{worker,sync}.service
fi
