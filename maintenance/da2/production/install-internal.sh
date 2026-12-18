#!/bin/bash
# Initial private installation: Bot wheel, Viewer output, pinned Node/Python dependencies.
# Existing installations are updated by scripts/deploy_taiko.sh.
set -euo pipefail
[[ $# -eq 3 && -x "$3/node" && -d "$3/lib" && -e /etc/taiko-da2/maintenance && ! -e /etc/taiko-da2/internal.env ]]
src="$(cd "$(dirname "$0")" && pwd)"
base=/opt/taiko-da2/runtime
[[ $EUID == 0 && -f "$1" && -f "$2/server/index.mjs" && -d "$2/public" && -d "$base/charts/ese" ]]
install -d -m755 "$base/ops" /etc/systemd/system/taiko-da2@viewer.service.d
install -m644 "$src/../legacy_guard.py" "$base/ops/"
install -m644 "$src/launch.py" "$src/guard.mjs" "$base/"
install -m755 "$3/node" "$base/node"
install -d -m755 "$base/lib"
for dependency in "$3"/lib/*; do
  case "${dependency##*/}" in
    pymysql|pymysql-*.dist-info|aiomysql|aiomysql-*.dist-info|__pycache__) continue ;;
  esac
  cp -a "$dependency" "$base/lib/"
done
python3 -IB "$src/build-groupmate.py" "$3/lib"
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
{
  cat "$src/viewer-internal.conf"
  printf 'ExecStart=\nExecStart=%s/node --import %s/guard.mjs %s/server/index.mjs\n' "$base" "$base" "$base"
} > /etc/systemd/system/taiko-da2@viewer.service.d/viewer-internal.conf
install -d -m755 /etc/systemd/system/taiko-da2@bot.service.d
install -m644 "$src/bot-internal.conf" /etc/systemd/system/taiko-da2@bot.service.d/
systemctl daemon-reload
systemd-analyze verify taiko-da2-internal.target taiko-da2@{bot,viewer,worker,sync,timer}.service taiko-da2-{read,compute}.socket
