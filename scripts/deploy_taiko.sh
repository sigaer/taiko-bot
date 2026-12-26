#!/usr/bin/env bash
# Publish only the approved installed PG release. Business data stays in place.
set -euo pipefail
[[ $# == 2 ]] || exit 64
component=bot
version=$1
if [[ "$1" == --viewer ]]; then
  component=viewer
  version=$2
elif [[ "$2" != 0 ]]; then
  exit 64
fi
exec 9>/run/lock/taiko-da2-publish.lock
flock -n 9 || exit 75
src=$(cd "$(dirname "$0")/../maintenance/da2/production" && pwd)
dest=/opt/taiko-da2/publisher
python3 -IB - "$src" "$component" "$version" <<'PYTHON'
import sys
sys.path.insert(0, sys.argv[1])
from publish import artifact, verify_bot, verify_runtime
if artifact(sys.argv[2])[0] != sys.argv[3]:
    sys.exit("Release manifest and version disagree")
if sys.argv[2] == 'bot':
    verify_runtime()
    verify_bot()
PYTHON
install -d -m755 "$dest/production" "$dest/edge"
install -m644 "$src"/../{live_edge,policy,fences,host,bot_transition}.py "$dest/"
install -m644 "$src"/../edge/*.inc "$dest/edge/"
install -m644 "$src"/{publish.py,release.json,dashboard.py,taiko-da2-dashboard.socket,taiko-da2-dashboard@.service,taiko-da2-www.*,taiko-da2-https.*,taiko-da2-tja*,tja.py,install-tja.sh,viewer-internal.conf,viewer-pg.conf} "$dest/production/"
if [[ "$component" == viewer ]]; then
  exec python3 -IB "$dest/production/publish.py" viewer "$version"
fi
install -D -m644 "$src/makina/catalog.py" "$dest/production/makina/catalog.py"
install -m644 "$src"/{taiko-da2@.service,taiko-da2-read.*,bot-business.conf,bot-internal.conf,taiko-da2-compute.*,taiko-onebot.conf,login.py,taiko-da2-login*,taiko-da2-account.*,taiko-da2-backup.service,taiko-da2-watch.service,taiko-bot-proxy.conf,taiko-da2-internal.target} "$dest/production/"
install -m644 "$src"/{catalog_refresh.py,catalog_refresh.sh,random_increment.py,practice.py,taiko-da2-catalog.*,taiko-da2-practice.*} "$dest/production/"
install -m644 "$src"/{install-public.sh,taiko-da2-public*,taiko-da2-titles*} "$dest/production/"
install -d -m755 "$dest/production/loopback"
install -m644 "$src"/loopback/{install.sh,listen.py,bridge.conf,taiko-da2-loopback*} "$dest/production/loopback/"
install -m644 "$src"/../../../taiko_bot/cli/storage_maintenance.py "$src"/taiko-da2-{tmp-cleanup,storage-maintenance}.* "$dest/production/"
bash "$src/install-catalog.sh"
exec python3 -IB "$dest/production/publish.py" bot "$1"
