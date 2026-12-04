#!/usr/bin/env bash
# Code-only rollback. Never restore SQLite, rewards, entitlements or player data.
set -euo pipefail
[[ $# == 1 ]] || { echo 'Usage: rollback_taiko_code.sh PRIVATE_BACKUP_DIRECTORY' >&2; exit 2; }
backup="$(realpath "$1")"
[[ "$backup" =~ ^/[a-zA-Z0-9_./-]+$ ]] || exit 2
version="$(<"$backup/previous-version")"
[[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || exit 2
exec 9>/run/lock/taiko-deploy.lock
flock -n 9 || exit 75
release="/opt/taiko-bot/releases/$version"
if [[ ! -d "$release" ]]; then
    (cd "$backup" && sha256sum -c release.tar.sha256)
    tar -xf "$backup/release.tar" -C /opt/taiko-bot/releases
fi
"$release/bin/python" -I -c 'import importlib.metadata as m,sys; assert m.version("taiko-bot")==sys.argv[1]' "$version"
# Older code contains the retired weekly writer. Suspend Makina while retaining
# its database and all permanent assets; re-enable only with a corrected release.
printf 'TAIKO_MAKINA_STATE=\n' > "$backup/makina-paused.env"
chmod 600 "$backup/makina-paused.env"
install -d -m 755 /etc/systemd/system/taiko-bot.service.d
printf '[Service]\nEnvironmentFile=%s/makina-paused.env\n' "$backup" \
    > /etc/systemd/system/taiko-bot.service.d/zzzz-makina-code-rollback.conf
ln -s "$release" /opt/taiko-bot/rollback.next
mv -T /opt/taiko-bot/rollback.next /opt/taiko-bot/current
systemctl daemon-reload
systemctl restart taiko-bot.service
systemctl is-active --quiet taiko-bot.service
echo "Bot code rolled back to $version; Makina suspended; player databases retained."
