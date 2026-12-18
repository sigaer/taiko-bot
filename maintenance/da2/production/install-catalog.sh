#!/bin/bash
set -euo pipefail
base=$(cd "$(dirname "$0")" && pwd)
writer=/opt/taiko-da2/publisher/production
root=/home/sigaer/taiko-open-resources
install -d -m755 "$root/public" "$writer/renderer/scripts" "$writer/renderer/node_modules"
for file in taiko-bot-{,core-,cover-,dress-,nameplate-,fumens-}assets.zip taiko-bot-fumens-renamed.zip; do
 if [[ ! -e "$root/public/$file" ]]; then ln "$root/$file" "$root/public/$file"; fi
done
install -m644 "$base"/{ese_refresh.py,ese_refresh.sh,catalog_auxiliary.sh,catalog_ancillary.sh,catalog_images.sh,install_charts.py} "$writer/"
install -m644 "$base/../../../scripts/build_open_resource_archives.sh" "$writer/"
TAIKO_OPEN_RESOURCE_DIR="$root/public" bash "$writer/build_open_resource_archives.sh" metadata
viewer="$base/../../../../taiko-forum/taiko_viewer"
if [[ -f "$viewer/scripts/extract_title_song_relations.py" ]]; then
 install -m644 "$viewer"/scripts/{extract_title_song_relations,title_relation_ids}.py "$writer/"
 install -m644 "$viewer/scripts/render_catalog_images.mjs" "$writer/renderer/scripts/"
 if [[ -d "$viewer/node_modules/playwright-core" ]]; then
  cp -aL "$viewer/node_modules/playwright-core" "$writer/renderer/node_modules/"
 fi
fi
ln -sfn /opt/taiko-da2/tja-runtime "$writer/renderer/.tja-runtime"
