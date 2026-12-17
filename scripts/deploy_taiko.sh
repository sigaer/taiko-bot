#!/usr/bin/env bash
# Switch only a previously verified installed release. Never copy business data.
set -euo pipefail
# Retired on the DA2 host: never let this legacy branch restart the old bot,
# public API, sync receiver, song updater or viewer bridge. Deploy DA2 from the
# migration/da2-postgresql worktree instead.
if [[ -e /etc/taiko-da2/accepted-run.env ]]; then
    echo 'Legacy taiko-bot deploy is retired on this DA2 host; use the migration/da2-postgresql deployment.' >&2
    exit 2
fi
[[ $# == 2 || ( $# == 3 && "$3" == screen ) ]] || { echo 'Usage: deploy_taiko.sh VERSION LEGACY_NB_PID_OR_0 [screen]' >&2; exit 2; }
version="$1"
legacy_pid="$2"
[[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ && "$legacy_pid" =~ ^[0-9]+$ ]] || exit 2
exec 9>/run/lock/taiko-deploy.lock
flock -n 9 || exit 75
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
release="/opt/taiko-bot/releases/$version"
"$release/bin/python" -I -c 'import importlib.metadata as m,sys; assert m.version("taiko-bot")==sys.argv[1]; import taiko_bot,taiko_store,runtime_memory; assert all("site-packages" in x.__file__ for x in (taiko_bot,taiko_store,runtime_memory))' "$version"
"$release/bin/pip" check
# Check that a complete index can be read. Catalog freshness never blocks deployment.
if systemctl is-active --quiet taiko-bot.service; then
  "$release/bin/python" -I -B -m taiko_bot.portfolio.catalog_material \
    --service-pid "$(systemctl show taiko-bot.service -p MainPID --value)"
fi
launch_mode="${3:-systemd}"
bot_only="${TAIKO_DEPLOY_BOT_ONLY:-0}"
[[ "$bot_only" == 0 || "$bot_only" == 1 ]] || { echo 'TAIKO_DEPLOY_BOT_ONLY must be 0 or 1' >&2; exit 2; }
# The Sync Dispatcher and the bridge the Viewer starts publish scores with the
# installed taiko_store. A Bot-only switch leaves the dispatcher on the old
# code, and two writers that disagree on retention reclaim each other's
# generations. A release that changes the store must restart every writer.
store_digest() {
  "$1" -I -c 'import hashlib,importlib.util,pathlib
root=pathlib.Path(importlib.util.find_spec("taiko_store").origin).parent
digest=hashlib.sha256()
for path in sorted(root.rglob("*.py")):
    digest.update(path.relative_to(root).as_posix().encode()+b"\0"+path.read_bytes()+b"\0")
print(digest.hexdigest())'
}
if [[ "$bot_only" == 1 && -x /opt/taiko-bot/current/bin/python ]]; then
  [[ "$(store_digest "$release/bin/python")" == "$(store_digest /opt/taiko-bot/current/bin/python)" ]] || {
    echo 'taiko_store differs from the running release: deploy without TAIKO_DEPLOY_BOT_ONLY so every score writer restarts' >&2
    exit 1
  }
fi
mode_file=/home/sigaer/taiko/runtime/bot-launch-mode
if [[ $# == 2 && -f "$mode_file" ]]; then launch_mode="$(<"$mode_file")"; fi
[[ "$launch_mode" == systemd || "$launch_mode" == screen ]] || { echo 'Unknown Bot launch mode' >&2; exit 1; }
if [[ "$launch_mode" == screen ]]; then
  /usr/bin/python3 "$root/scripts/taiko_screen.py" stop
fi
if [[ "$legacy_pid" != 0 ]]; then
  [[ "$(readlink -f "/proc/$legacy_pid/cwd")" == /home/sigaer/taiko ]] || exit 1
  [[ "$(tr '\0' ' ' <"/proc/$legacy_pid/cmdline")" == *'/usr/local/bin/nb run '* ]] || exit 1
  mapfile -t children < <(pgrep -P "$legacy_pid" || true)
  [[ ${#children[@]} == 1 ]] || { echo 'Unexpected legacy process tree' >&2; exit 1; }
  [[ "$(tr '\0' ' ' <"/proc/${children[0]}/cmdline")" == *'python bot.py '* ]] || exit 1
  screen -S taiko -p 0 -X stuff $'\003'
  for _ in $(seq 1 45); do
    if ! kill -0 "$legacy_pid" 2>/dev/null && ! kill -0 "${children[0]}" 2>/dev/null; then break; fi
    sleep 1
  done
  ! kill -0 "$legacy_pid" 2>/dev/null
  ! kill -0 "${children[0]}" 2>/dev/null
fi
ln -s "$release" /opt/taiko-bot/current.next
mv -T /opt/taiko-bot/current.next /opt/taiko-bot/current
bridge_active=0
if systemctl is-active --quiet taiko-viewer-bridge.service; then bridge_active=1; fi
install -m 644 "$root/deploy/services/taiko-bot.service" /etc/systemd/system/
if [[ "$bot_only" == 0 ]]; then
install -m 644 "$root/deploy/services/taiko-public-api.service" /etc/systemd/system/
install -m 644 "$root/deploy/services/taiko-sync-dispatch.service" /etc/systemd/system/taiko-sync-receiver.service
# Supersede the existing recovery interpreter override with the release pointer.
install -d -m 755 /etc/systemd/system/taiko-sync-receiver.service.d
install -m 644 "$root/deploy/services/taiko-sync-runtime.conf" /etc/systemd/system/taiko-sync-receiver.service.d/zz-publication-runtime.conf
# Historical Viewer drop-ins pinned an older private worker even after Bot
# releases. Apply the shared release pointer; Viewer restart remains owned by
# its standard deploy_forum_web.sh procedure.
install -d -m 755 /etc/systemd/system/taiko-viewer.service.d
install -m 644 "$root/deploy/services/taiko-viewer-python.conf" /etc/systemd/system/taiko-viewer.service.d/zzzzzz-taiko-center-python.conf
install -m 644 "$root/deploy/offline/taiko-song-update.service" /etc/systemd/system/
install -m 644 "$root/deploy/services/taiko-storage-maintenance.service" /etc/systemd/system/
install -m 644 "$root/deploy/offline/taiko_admin_backup.cron" /etc/cron.d/taiko-admin-backup
fi
systemctl daemon-reload
# This long-running reader imports the same Bot package. Switching the pointer
# alone leaves its projection and contract code on the previous release.
if [[ "$bridge_active" == 1 ]]; then
  systemctl restart taiko-viewer-bridge.service
  systemctl is-active --quiet taiko-viewer-bridge.service
fi
if [[ "$bot_only" == 0 ]]; then
for service in taiko-public-api taiko-sync-receiver taiko-song-update; do
  systemctl restart "$service"
  systemctl is-active --quiet "$service"
done
fi
if [[ "$launch_mode" == screen ]]; then
  /usr/bin/python3 "$root/scripts/taiko_screen.py" start
else
  systemctl enable taiko-bot
  systemctl restart taiko-bot
fi
for _ in $(seq 1 45); do
  if curl -fsS --max-time 2 http://127.0.0.1:37564/internal/bot-pool >/dev/null; then
    echo "Taiko $version active from $release"
    /usr/bin/python3 "$root/scripts/prune_releases.py" "$version" --apply
    exit 0
  fi
  sleep 1
done
echo 'Taiko did not become healthy; stopped without fallback' >&2
exit 1
