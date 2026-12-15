#!/usr/bin/env bash
# Publish only the approved installed PG release. Business data stays in place.
set -euo pipefail
[[ $# == 2 && "$1" == 0.47.1 && "$2" == 0 ]] || exit 64
exec 9>/run/lock/taiko-da2-publish.lock
flock -n 9 || exit 75
src=$(cd "$(dirname "$0")/../maintenance/da2/production" && pwd)
dest=/opt/taiko-da2/publisher
install -d -m755 "$dest/production" "$dest/edge"
install -m644 "$src"/../{live_edge,policy,fences,host}.py "$dest/"
install -m644 "$src"/../edge/*.inc "$dest/edge/"
install -m644 "$src"/{publish.py,launch.py,dashboard.py,taiko-da2-dashboard.socket,taiko-da2-dashboard@.service,taiko-da2-www.*,taiko-da2-https.*,bot-business.conf,bot-internal.conf,taiko-da2-compute@.service,taiko-onebot.conf,login.py,taiko-da2-login*,taiko-da2-account*,taiko-da2-backup.service,taiko-da2-tja*,tja.py,install-tja.sh,taiko-bot-proxy.conf,viewer-internal.conf,viewer-pg.conf,taiko-da2-internal.target} "$dest/production/"
install -m644 "$src"/{catalog_refresh.py,catalog_refresh.sh,random_increment.py,practice.py,taiko-da2-catalog.*,taiko-da2-practice.*} "$dest/production/"
install -m644 "$src"/{install-public.sh,taiko-da2-public*,taiko-da2-titles*} "$dest/production/"
install -d -m755 "$dest/production/loopback"
install -m644 "$src"/loopback/{install.sh,listen.py,bridge.conf,taiko-da2-loopback*} "$dest/production/loopback/"
install -m644 "$src"/../../../taiko_bot/cli/storage_maintenance.py "$src"/taiko-da2-{tmp-cleanup,storage-maintenance}.* "$dest/production/"
bash "$src/install-catalog.sh"
exec python3 -IB "$dest/production/publish.py" bot "$1"
