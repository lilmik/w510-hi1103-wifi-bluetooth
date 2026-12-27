#!/bin/bash
set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
base=$(cd -- "$(dirname -- "$0")" && pwd -P)
(cd "$base" && sha256sum --quiet -c SHA256SUMS)
exec /usr/bin/python3 -I "$base/w510.py" install "$@"
