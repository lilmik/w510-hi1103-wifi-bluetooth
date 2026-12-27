#!/bin/bash
set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
name=w510-hi1103-wifi-bluetooth.service
unit=/etc/systemd/system/$name
root=/usr/local/lib/w510-hi1103-wifi-bluetooth
ctl=/usr/local/sbin/w510-hi1103-wifi-bluetooth
pending=$root/.autostart-pending
render() {
cat <<'UNIT'
[Unit]
Description=Huawei W510 Hi1103 Wi-Fi and Bluetooth
Wants=NetworkManager.service bluetooth.service
After=local-fs.target NetworkManager.service bluetooth.service
RequiresMountsFor=/usr/local
ConditionKernelCommandLine=!hi1103_wifi_bt.disable=1
ConditionPathExists=/usr/local/sbin/w510-hi1103-wifi-bluetooth
ConditionPathExists=!/usr/local/lib/w510-hi1103-wifi-bluetooth/.autostart-pending
ConditionPathExists=!/sys/module/hi110x
ConditionPathExists=!/sys/module/w510_hi110x
ConditionPathExists=!/sys/module/hi1103_wifi_bt
ConditionPathExists=!/run/hi1103-wifi-bt

[Service]
Type=oneshot
RemainAfterExit=yes
UMask=0077
TimeoutStartSec=20min
ExecStartPre=/bin/sh -ec 'modprobe bluetooth && systemctl start bluetooth.service'
ExecStartPre=/usr/bin/touch /usr/local/lib/w510-hi1103-wifi-bluetooth/.autostart-pending
ExecStartPre=/usr/bin/sync -f /usr/local/lib/w510-hi1103-wifi-bluetooth/.autostart-pending
ExecStart=/usr/local/sbin/w510-hi1103-wifi-bluetooth start
ExecStartPost=/usr/bin/unlink /usr/local/lib/w510-hi1103-wifi-bluetooth/.autostart-pending
Restart=no

[Install]
WantedBy=multi-user.target
UNIT
}
action=${1:-enable}
case "$action" in
  show) render; exit ;;
  enable|disable|check) ;;
  *) echo '用法 bash autostart.sh enable|disable|check|show'; exit 2 ;;
esac
[[ $EUID == 0 ]] || { echo '请使用 sudo'; exit 1; }
[[ -d /run/systemd/system ]] || { echo '需要正在运行的 systemd'; exit 1; }
if [[ -L $unit ]] || { [[ -e $unit ]] && ! render | cmp -s - "$unit"; }; then
    echo '已有不同的服务文件，未覆盖'; exit 1
fi
if [[ $action == disable ]]; then
    if [[ -f $unit ]]; then
        systemctl disable "$name"
        unlink "$unit"
        systemctl daemon-reload
    fi
    echo '已取消自启动，未卸载运行中的驱动'
    exit
fi
[[ -w /etc/systemd/system ]] || { echo '无法写入系统服务目录'; exit 1; }
systemctl cat NetworkManager.service bluetooth.service >/dev/null
[[ $action != check ]] || exit 0
[[ -x $ctl && $ctl -ef $root/w510.py ]] || { echo '请先安装联合驱动'; exit 1; }
if [[ ! -f $unit ]]; then
    tmp=$(mktemp -d)
    trap 'unlink "$tmp/$name" 2>/dev/null || true; rmdir "$tmp"' EXIT
    render >"$tmp/$name"
    if command -v systemd-analyze >/dev/null; then systemd-analyze verify "$tmp/$name"; fi
    install -m 0644 "$tmp/$name" "$unit"
fi
systemctl daemon-reload
systemctl enable "$name"
systemctl is-enabled "$name"
if [[ -f $pending ]]; then
    [[ ! -e /run/hi1103-wifi-bt && ! -e /sys/module/hi1103_wifi_bt ]] || { echo '尚有启动记录，请重启后再解除保护'; exit 1; }
    unlink "$pending"
fi
echo '已启用下次开机自动启动，未触碰当前驱动'
