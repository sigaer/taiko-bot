#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
package=${1:?verified bot package required}
test -f "$package/da2/public_scores.py"
install -m644 taiko-da2-titles.socket taiko-da2-public-score.socket /etc/systemd/system/
titles_changed=0
public_changed=0
for unit in taiko-da2-titles.service taiko-da2-public.service taiko-da2-public-score@.service; do
  path=/etc/systemd/system/$unit
  if sed "s|@PACKAGE@|$package|g" "$unit" |cmp -s - "$path"; then continue; fi
  sed "s|@PACKAGE@|$package|g" "$unit" |install -m644 /dev/stdin "$path"
  case "$unit" in
    taiko-da2-titles.service) titles_changed=1 ;;
    taiko-da2-public.service) public_changed=1 ;;
  esac
done
systemctl daemon-reload
systemctl enable --now taiko-da2-public-score.socket taiko-da2-titles.socket
if ((titles_changed)) || [[ ${TAIKO_DA2_COLD:-0} == 1 ]]; then
  systemctl try-restart taiko-da2-titles.service
fi
systemctl enable taiko-da2-public.service
if ((public_changed)) || [[ ${TAIKO_DA2_COLD:-0} == 1 ]]; then
  systemctl restart taiko-da2-public.service
else
  systemctl start taiko-da2-public.service
fi
for attempt in {1..45}; do
  if curl -fs --noproxy '*' --connect-timeout 1 --max-time 35 http://127.0.0.1:9999/api/titles |python3 -c 'import sys,json;data=json.load(sys.stdin);assert len(data["titles"])==data["total"]>0' 2>/dev/null; then
    curl -fsS --noproxy '*' --connect-timeout 1 --max-time 10 http://127.0.0.1:9999/api/song_data |python3 -c 'import sys,json;data=json.load(sys.stdin);assert data and all("aliases" in row for row in data)'
    exit 0
  fi
  sleep 1
done
exit 1
