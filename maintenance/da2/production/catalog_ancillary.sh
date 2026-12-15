#!/bin/bash
set -euo pipefail
here=/opt/taiko-da2/publisher/production
status=0
# Images share no PG writes with the V1 or Wiki worker. The two catalog
# transactions run sequentially so neither can overwrite the other's snapshot.
bash "$here/catalog_images.sh" &
charts=$!
for task in scores rating; do
 bash "$here/catalog_auxiliary.sh" "$task" || status=1
done
wait "$charts" || status=1
exit "$status"
