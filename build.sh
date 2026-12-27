#!/bin/bash
set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
cd "$(dirname "$0")"
k=$(uname -r)
[[ $(uname -m) == aarch64 && $k == *-arm64-desktop-rolling && -f /lib/modules/$k/build/Makefile ]] || { echo "缺少匹配的 Deepin rolling 内核头文件 linux-headers-$k 或内核类型不符。" >&2; exit 1; }
root=$PWD/cache
mkdir -p "$root"/{state,modules}
args=(--kernelsourcedir "/lib/modules/$k/build" -m w510-hi110x -v 0.2.3 --sourcetree "$PWD/src" --dkmstree "$root/state" --installtree "$root/modules" -k "$k")
tree=$root/state/w510-hi110x/0.2.3
if [[ ! -L $tree/source ]]; then dkms add "${args[@]}"; fi
ko=$tree/$k/aarch64/module/hi110x.ko
if [[ ! -f $ko ]]; then dkms build "${args[@]}" -j 8; fi
[[ $(modinfo -F vermagic "$ko") == "$k "* && $(modinfo -F name "$ko") == hi110x ]]
echo "DKMS 校验通过 $k"
