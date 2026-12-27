# 华为擎云 W510 · Hi1103 Wi-Fi

华为擎云 W510 板载 Hi1103 的 Linux Wi-Fi 驱动，使用 ACPI 和 PCIe。v0.2.3 是在 Deepin 25 上完成实际连接测试的基线。默认手动启动，未启用蓝牙。

| 验证项目 | 实测环境与结果 |
| --- | --- |
| 主机 | HUAWEIPGU-WBY0，ARM64，ACPI HISI1103 |
| PCIe | 19e5:1103 rev 02，0000:04:00.0，上游桥 0000:00:0c.0 |
| 内核 | 6.18.48-arm64-desktop-rolling |
| 网络 | NetworkManager 识别 wlan0，5 GHz、80 MHz 连接，绑定 wlan0 的 5 次公网 ping 全部成功 |

仅验证过上述硬件和内核。2.4 GHz、休眠恢复和其他内核尚未验证。首次安装程序检查机型和内核。模块未签名，要求签名的系统不能直接加载。

## 安装前准备

在已验证的内核上安装 dkms、匹配的内核头文件、编译工具、Python 3、kmod、iw 和 util-linux。请先保存工作。驱动会操作 GPIO 和 PCIe 电源，测试可能导致系统无响应。

还需要以下两项本地文件，仓库和 Release 均不包含它们。

1. 有权使用的 UOS 1042 L410 PCIe 版 Hi1103 固件。准备一个包含 `vendor/` 的目录，保留 [firmware.sha256](firmware.sha256) 列出的相对路径。准备程序会核对版本，将三个配置文件中的固件路径改到 `/run/w510-hi1103/`，并在板级配置中设置唤醒反相参数。不要混用 SDIO 版配置。
2. 本机的 `calibration.bin`，权限 0600。格式为 1536 字节 WLAN 原始记录，后接 12 字节无分隔符的 ASCII 十六进制 MACWLAN。实测板的 MACWLAN 位于 WLAN 起点加 0x1080，两个 160 MHz 记录区按原样保留。若已有本机且布局相同的 EEPROM 备份，可用下方工具离线提取。不要使用其他机器的校准文件，不要上传 EEPROM、MAC 或生成的 out 目录。

```bash
python3 -I calibration.py /path/to/board-eeprom.bin /private/path/calibration.bin
chmod 600 /private/path/calibration.bin
```

## 构建与安装

在仓库根目录执行。将示例路径替换为自己的本地路径。先用普通用户构建并准备安装目录。

```bash
bash build.sh
python3 -I prepare.py /path/to/L410 /private/path/calibration.bin
```

使用 v0.2.3 Release 的预编译模块时，可以用下面一条命令代替上面两条。程序会校验模块 SHA-256 和内核版本。

```bash
python3 -I prepare.py /path/to/L410 /private/path/calibration.bin --module /path/to/hi110x.ko
```

确认准备完成后安装，再手动启动。

```bash
sudo /usr/bin/python3 -I out/install.py /private/path/calibration.bin
sudo /usr/local/sbin/w510-wifi start
iw dev
nmcli device status
```

安装时不会重载已有模块。若已加载旧版，请正常重启后再启动。每次重启后只需手动执行 `sudo /usr/local/sbin/w510-wifi start`。成功应看到新的 managed 接口，只有 phy0 不代表接口注册成功。

## 维护与恢复

Deepin 25 的只读系统分区无需修改。程序和私有 DKMS 树位于 `/usr/local/lib/w510-hi1103`，运行时副本位于 `/run/w510-hi1103`。没有系统级 DKMS 注册或开机加载项。更新到其他 Deepin ARM64 desktop rolling 内核后，首次手动启动会尝试按当前头文件构建并缓存，内核接口变化可能需要额外移植。

| 操作 | 命令 |
| --- | --- |
| 查看状态 | `sudo /usr/local/sbin/w510-wifi status` |
| 校验安装 | `sudo /usr/local/sbin/w510-wifi verify` |
| 构建或检查当前内核模块 | `sudo /usr/local/sbin/w510-wifi build` |
| 查看过滤后的内核日志 | `sudo /usr/local/sbin/w510-wifi logs` |
| 删除安装目录和管理命令 | `sudo /usr/local/sbin/w510-wifi uninstall` |

**驱动没有完整的热卸载路径，禁止强制卸载。** 卸载后重启以清除已加载的模块。启动失败时保留日志，重启后不会自动重试。分享日志前请检查隐私信息。

## 源码来源

基于 [misaka-imouto/linux-l410 的 Hi110x 驱动](https://github.com/misaka-imouto/linux-l410/tree/605608dcd74e7322e6609b9cb3bfedc17cdf089b/drivers/staging/hi110x)。W510 适配包括昆鹏板级 GPIO、电源回调、PCIe 链路检查、本机校准副本以及 ACPI 环境下的网卡注册。保留单模块构建所需的共用平台代码。许可证见 [GPL-2.0](LICENSE)，各文件原有声明保留。
