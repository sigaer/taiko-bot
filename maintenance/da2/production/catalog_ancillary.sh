#!/bin/bash
set -euo pipefail
here=/opt/taiko-da2/publisher/production
status=0
# Images share no PG writes with the V1 or Wiki worker. The two catalog
# transactions run sequentially so neither can overwrite the other's snapshot.
bash "$here/catalog_images.sh" &
charts=$!
# Start previews as soon as the TJA catalog is committed, even if simulation fails.
if ! /usr/bin/python3 -IB "$here/random_increment.py" --apply --reload; then
  wait "$charts" || true
  exit 1
fi
auxiliary() { bash "$here/catalog_auxiliary.sh" "$1"; }
auxiliary song-mirror || status=1
if auxiliary audio; then
  auxiliary branch-mirror || status=1
else
  echo 'Audio incomplete, retained previous OSS manifest.' >&2
  status=1
fi
auxiliary scores || status=1
if auxiliary rating; then
  auxiliary v1-mirror || status=1
else
  status=1
fi
wait "$charts" || status=1
exit "$status"
