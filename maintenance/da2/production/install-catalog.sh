#!/bin/bash
set -euo pipefail
base=$(cd "$(dirname "$0")" && pwd)
writer=/opt/taiko-da2/publisher/production
root=/home/sigaer/taiko-open-resources
viewer=/home/sigaer/taiko/taiko-forum/taiko_viewer
for dependency in "$viewer"/scripts/{extract_title_song_relations.py,title_relation_ids.py,render_catalog_images.mjs} \
 "$viewer/node_modules/playwright-core/index.mjs" /opt/taiko-da2/tja-runtime/chart-image.js /usr/bin/chromium; do
 if [[ ! -s "$dependency" ]]; then
  echo "Missing catalog renderer dependency: $dependency" >&2
  exit 1
 fi
done
install -d -m755 "$root/public" "$writer/renderer/scripts" "$writer/renderer/node_modules"
for file in taiko-bot-{,core-,cover-,dress-,nameplate-,fumens-}assets.zip taiko-bot-fumens-renamed.zip; do
 if [[ ! -e "$root/public/$file" ]]; then ln "$root/$file" "$root/public/$file"; fi
done
install -m644 "$base"/{ese_refresh.py,ese_refresh.sh,catalog_auxiliary.sh,catalog_ancillary.sh,catalog_images.sh,chart_access.py,install_charts.py} "$writer/"
install -m644 "$base/../../../scripts/build_open_resource_archives.sh" "$writer/"
TAIKO_OPEN_RESOURCE_DIR="$root/public" bash "$writer/build_open_resource_archives.sh" metadata
install -m644 "$viewer"/scripts/{extract_title_song_relations,title_relation_ids}.py "$writer/"
install -m644 "$viewer/scripts/render_catalog_images.mjs" "$writer/renderer/scripts/"
# Workspace ACLs on node_modules can deny the renderer service account access.
rsync -rL --perms --chmod=D755,F644 "$viewer/node_modules/playwright-core/" "$writer/renderer/node_modules/playwright-core/"
ln -sfn /opt/taiko-da2/tja-runtime "$writer/renderer/.tja-runtime"
(
 cd "$writer/renderer"
 runuser -u taiko-worker -- /opt/taiko-da2/runtime/node --input-type=module -e '
  import { access, constants } from "node:fs/promises";
  import { chromium } from "playwright-core";
  await access(".tja-runtime/chart-image.js", constants.R_OK);
  await access("scripts/render_catalog_images.mjs", constants.R_OK);
  await access("/usr/bin/chromium", constants.X_OK);'
)
