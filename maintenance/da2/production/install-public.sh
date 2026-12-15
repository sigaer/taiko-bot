#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
package=$(sed -n 's|^BindReadOnlyPaths=\(/opt/taiko-da2/bot-[^:]*\):/opt/taiko-da2/final-1214/bot$|\1|p' bot-business.conf)
test -f "$package/da2/public_scores.py"
install -m644 taiko-da2-titles.socket taiko-da2-public-score.socket /etc/systemd/system/
for unit in taiko-da2-titles.service taiko-da2-public.service taiko-da2-public-score@.service; do
  sed "s|@PACKAGE@|$package|" "$unit" |install -m644 /dev/stdin "/etc/systemd/system/$unit"
done
systemctl daemon-reload
systemctl enable --now taiko-da2-public-score.socket taiko-da2-titles.socket
systemctl try-restart taiko-da2-titles.service
systemctl enable taiko-da2-public.service
systemctl restart taiko-da2-public.service
for attempt in {1..45}; do
  if curl -fs --noproxy '*' http://127.0.0.1:9999/api/titles |python3 -c 'import sys,json;data=json.load(sys.stdin);assert len(data["titles"])==data["total"]>0' 2>/dev/null; then
    curl -fsS --noproxy '*' http://127.0.0.1:9999/api/song_data |python3 -c 'import sys,json;data=json.load(sys.stdin);assert data and all("aliases" in row for row in data)'
    exit 0
  fi
  sleep 1
done
exit 1
