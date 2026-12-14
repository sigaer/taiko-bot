#!/bin/bash
# Install private validation units only. Never replace the public release links.
set -euo pipefail
[[ $# -eq 2 && -e /etc/taiko-da2/maintenance && ! -e /etc/taiko-da2/internal.env ]]
src="$(cd "$(dirname "$0")" && pwd)"
base=/opt/taiko-da2/final-1214
[[ $EUID == 0 && -f "$1" && -f "$2/server/index.mjs" && -d "$2/public" && -d "$base/charts/ese" ]]
install -d -m755 "$base/ops" /etc/systemd/system/taiko-da2@viewer.service.d
install -m644 "$src/../legacy_guard.py" "$base/ops/"
install -m644 "$src/launch.py" "$src/guard.mjs" "$base/"
install -m755 /opt/taiko-da2/wave3-1214/node "$base/node"
cp -a /opt/taiko-da2/wave3-1214/lib/. "$base/lib/"
python3 -IB "$src/build-groupmate.py"
prior=$(mktemp -d "$base/.prior.XXXXXXXX")
for item in bot server public; do
  if [[ -e "$base/$item" ]]; then mv "$base/$item" "$prior/"; fi
done
echo "prior build: $prior"
python3 -IB -m zipfile -e "$1" "$base/bot"
cp -a "$2/server" "$2/public" "$base/"
chmod -R a+rX "$base/server" "$base/public" "$base/bot"
for name in taiko-da2@.service taiko-da2-internal.target taiko-da2-{read,compute}{@.service,.socket}; do
  install -m644 "$src/$name" /etc/systemd/system/
done
install -m644 "$src/viewer-internal.conf" /etc/systemd/system/taiko-da2@viewer.service.d/
install -d -m755 /etc/systemd/system/taiko-da2@bot.service.d
install -m644 "$src/bot-internal.conf" /etc/systemd/system/taiko-da2@bot.service.d/
systemctl daemon-reload
systemd-analyze verify taiko-da2-internal.target taiko-da2@{bot,viewer,worker,sync,timer}.service taiko-da2-{read,compute}.socket
