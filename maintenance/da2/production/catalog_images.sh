#!/bin/bash
set -euo pipefail
here=/opt/taiko-da2/publisher/production
runtime=/opt/taiko-da2/bot-env/bin/python
bot=$(systemctl show taiko-da2@worker --property=BindReadOnlyPaths --value |
  tr ' ' '\n' | sed -n 's|:/opt/taiko-da2/runtime/bot:rbind$||p')
assets=/home/sigaer/taiko/assets
packages=/home/sigaer/taiko-open-resources/public
common=(--pipe --wait --quiet --collect -p ProtectHome=yes -p ProtectSystem=strict -p PrivateTmp=yes -p NoNewPrivileges=yes
 -p InaccessiblePaths=-/run/taiko-da2-pg -p InaccessiblePaths=-/run/mysqld -p WorkingDirectory=/tmp)
# Use one public projection for collection, rendering and the Viewer check.
catalog=$(mktemp)
trap 'unlink "$catalog"' EXIT
bash "$here/catalog_auxiliary.sh" images > "$catalog"
chart_access() {
 local access=(-p User=taiko-viewer -p BindReadOnlyPaths="$assets/fumens:/run/taiko-daily/fumens")
 if [[ "$1" == repair ]]; then
  access=(-p BindPaths="$assets/fumens:/run/taiko-daily/fumens")
 fi
 systemd-run "${common[@]}" "${access[@]}" -p PrivateNetwork=yes -p CapabilityBoundingSet= \
  -p BindReadOnlyPaths="$bot:/opt/taiko-da2/runtime/bot" \
  "$runtime" -IB "$here/chart_access.py" "$1" < "$catalog"
}
status=0
chart_access repair || status=1
for operation in wiki render; do
 # A stalled Wiki download must not prevent the offline TJA pass.
 network=(-p RuntimeMaxSec=10min)
 if [[ "$operation" == render ]]; then network=(-p PrivateNetwork=yes); fi
 systemd-run "${common[@]}" "${network[@]}" -p User=taiko-worker \
   -p BindReadOnlyPaths="$assets/fumens:/run/taiko-daily/fumens" -p BindReadOnlyPaths="$bot:/opt/taiko-da2/runtime/bot" \
   --setenv=TAIKO_OFFLINE_ROOT=/tmp/daily --setenv=HOME=/tmp --setenv=PATH=/opt/taiko-da2/runtime:/usr/bin:/bin \
   "$runtime" -IB -m da2.catalog_images "$operation" < "$catalog" |
  systemd-run "${common[@]}" -p PrivateNetwork=yes -p CapabilityBoundingSet= \
   -p BindPaths="$assets/fumens:/run/taiko-daily/fumens" -p BindPaths="$packages:/run/taiko-daily/packages" \
   /usr/bin/python3 -IB "$here/install_charts.py" "$operation" |
  bash "$here/catalog_auxiliary.sh" chart-mirror || status=1
done
chart_access verify || status=1
if [[ -e "$packages/.fumens-pending" ]]; then
 systemd-run "${common[@]}" -p PrivateNetwork=yes -p CapabilityBoundingSet= \
  -p BindReadOnlyPaths="$assets:/run/taiko-daily/assets" -p BindPaths="$packages:/run/taiko-daily/packages" \
  --setenv=TAIKO_SOURCE_ROOT=/run/taiko-daily --setenv=TAIKO_OPEN_RESOURCE_DIR=/run/taiko-daily/packages \
  /bin/bash "$here/build_open_resource_archives.sh" fumens
 rm -f "$packages/.fumens-pending"
fi
exit "$status"
