#!/bin/bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
base=/opt/taiko-da2
runtime=${1:?Viewer installation directory}/server/tja-runtime
test -r "$runtime/calculate.py"
test -r "$runtime/image-frame.js"
install -m 0644 "$here/tja.py" "$base/tja.py"
ln -sfn "$runtime" "$base/tja-runtime"
install -m 0644 "$here/taiko-da2-tja.socket" "$here/taiko-da2-tja@.service" /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now taiko-da2-tja.socket
