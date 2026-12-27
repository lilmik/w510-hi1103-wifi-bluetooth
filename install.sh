#!/bin/bash
set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
base=$(cd -- "$(dirname -- "$0")" && pwd -P)
(cd "$base" && sha256sum --quiet -c SHA256SUMS)
auto=yes
args=()
for arg in "$@"; do
    case "$arg" in
        --no-autostart) auto=no ;;
        --check|--help|-h) auto=no; args+=("$arg") ;;
        *) args+=("$arg") ;;
    esac
done
if [[ $auto == yes ]]; then
    if [[ ! -d /run/systemd/system ]]; then
        echo '未检测到 systemd，将使用手动启动'
        auto=no
    else
        bash "$base/autostart.sh" check
    fi
fi
/usr/bin/python3 -I "$base/w510.py" install "${args[@]}"
if [[ $auto == yes ]]; then
    bash "$base/autostart.sh" enable || {
        echo '驱动已安装，自动启动设置未完成。修复后请运行 sudo bash autostart.sh enable'
        exit 1
    }
fi
