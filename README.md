# 华为擎云 W510 Hi1103 Wi-Fi 与蓝牙 DKMS 驱动 v0.3.0

目标是 HUAWEIPGU-WBY0 ARM64、ACPI HISI1103、PCIe 19e5:1103 rev 02 和 SPI0.COM2 SC16IS750。只支持匹配的主板和拓扑。v0.3.0 正式版已在 Deepin 25 的 6.18.48-arm64-desktop-rolling 上完成重启后手动启动、5 GHz Wi-Fi 连接和蓝牙扫描测试。自动启动服务已通过配置核验，仍待下次开机实测。蓝牙配对、音频、休眠恢复及长期稳定性尚未验证。

请使用主分支或 [v0.3.0 发布页](https://github.com/lilmik/w510-hi1103-wifi/releases/tag/v0.3.0) 的 **w510-combo-dkms-0.3.0-autostart.tar.gz**。原始标签源码与旧版附件保留手动启动方式。已有 v0.3.0 用户只需运行新版包中的 `sudo bash autostart.sh enable`。

| 功能 | 实现与测试范围 |
| --- | --- |
| Wi-Fi | PCIe 和 cfg80211，使用 NetworkManager 管理。旧版已在 Deepin 6.18.48 上通过实际 5 GHz 联网测试。 |
| 蓝牙 | 通过 SPI 上的 SC16IS750 接入 BUART，4 Mbaud 与硬件流控，注册 Linux HCI 供 BlueZ 使用。早期联合实验版已发现周边设备。 |
| 内核升级 | 系统 DKMS 自动重编译或只读系统私有 DKMS 按需构建。两者均可使用 systemd 自动启动。 |

仅需要旧 Wi-Fi 版时可下载 [v0.2.3](https://github.com/lilmik/w510-hi1103-wifi/releases/tag/v0.2.3)。两版不能在同一次开机中切换。旧版用户请先保留原始固件与本机数据。

## 快速安装

需要 Python 3.9+、Bash、DKMS、make、GCC、kmod、coreutils、util-linux、iproute2、iw、NetworkManager、BlueZ，以及每个目标内核的开发包。Debian 系通常使用 linux-headers，Fedora 系通常使用 kernel-devel。内核必须启用 ARM64、ACPI、PCI、SPI、REGMAP_SPI、SERIAL_CORE、SERIAL_DEV_BUS、BT、CFG80211 和模块支持，并提供 Module.symvers。自动启动需要 systemd、NetworkManager 和 bluetooth 服务。没有 systemd 时使用手动启动。

准备两份本机输入。压缩包不含固件、设备地址、校准或预编译模块。

1. 有权使用的 UOS 1042 L410 PCIe 固件根目录，下面应包含 firmware.sha256 中的 vendor 路径。也可以使用已验证联合实验包的 firmware 目录。程序核对八个文件及转换后摘要。
2. 当前主板的 calibration.bin 和 bt.pair，均为权限 0600 的文件，放在同一个私有目录。已有本机原始 EEPROM 备份时，可用 `python3 -I board.py /path/to/eeprom.bin /path/to/new-private-dir` 离线提取。该工具仅支持已知布局，不能证明文件来自本机。不可复制其他机器的射频参数或地址。安装程序不会读取 I²C 总线。

解压后在包目录运行以下命令，按实际路径替换参数。

```bash
bash install.sh --check --firmware /path/to/L410 --board /path/to/private
sudo bash install.sh --firmware /path/to/L410 --board /path/to/private
```

第一条只读。第二条会写入系统并编译，在 systemd 系统默认启用下次开机启动，不立即加载或重启。追加 `--no-autostart` 可仅安装驱动。已有同名安装时拒绝覆盖。管理文件位于 /usr/local/lib/w510-combo，私有输入只由 root 读取。安装前请验证来源和压缩包摘要。

## 内核升级

- 自动选择后端，或用 `--mode system` 与 `--mode private` 指定。均使用同一份源码与 dkms.conf。
- 可写系统使用 /usr/src/w510-combo-0.3.0 和系统 DKMS，AUTOINSTALL=yes，由发行版 DKMS 钩子在安装新内核及头文件后重编译。执行 `dkms status` 查看结果。
- Deepin 等只读系统使用 /usr/local/lib/w510-combo/cache 内的私有 DKMS 树。新内核首次手动启动时构建，未注册到全局 DKMS。也可以在重启前为已有头文件的新内核提前运行 `sudo /usr/local/sbin/w510-combo build 内核完整版本号`。签名使用本机 DKMS 配置。强制签名时还需要系统信任对应证书，不要关闭安全启动。
- 当前支持候选分支为 6.6.x、6.18.x 和 7.0.x 至 7.4.x。构建依据目标头文件检测串口、平台回调、定时器、cfg80211 和 HCI 接口差异。缺少 sc16is7xx_probe 导出时使用本包独立的 ttyWSC0，避免覆盖系统 ttySC0。接口变化、新内核配置或其他补丁仍可能要求修改代码。保留可用旧内核，编译失败时先使用旧内核。

### ARM64 离线验证

具体构建和符号版本核对结果见 [TESTS.txt](TESTS.txt)。除上述 Deepin 6.18.48 外，以下内核仅做过离线测试，其他发行版的同版本内核可能使用不同的接口和配置。

| 头文件来源 | 测试版本 |
| --- | --- |
| Deepin | 6.6.159 HWE、6.18.36、6.18.48、7.2.6、7.3.0 rolling |
| [Ubuntu Mainline](https://kernel.ubuntu.com/mainline/) | 7.0.0、7.1.0、7.4.0 generic |

7.x 按目标头文件探测 cfg80211 的无线设备参数、管理帧和信道驻留请求的 cookie，以及 7.4 的 skb_unclone_full、密钥类型和旧 ioctl 回调是否可用。仅接受硬件支持的组密钥和成对密钥。尚未验证 P2P。Ubuntu Mainline 的测试在 ARM64 上重建了头文件包自带的构建工具，使用 Debian GCC 15 或 16 和配套 binutils。存在编译器构建版本、pahole 版本、部分函数栈帧及未使用参数警告。请使用与目标内核匹配的工具链。源码包不附带编译器、头文件或签名密钥。

## 开机自动启动与恢复

服务在 NetworkManager 和蓝牙服务之后运行一次，执行与手动测试相同的 `w510-combo start`。不会循环重试或强制卸载。新内核首次编译可能延长开机时间。首次测试请保留有线网络。

```bash
systemctl is-enabled w510-combo.service
systemctl status w510-combo.service
sudo journalctl -b -u w510-combo.service
sudo bash autostart.sh disable
sudo bash autostart.sh enable
```

最后两条分别用于关闭和开启自启动，均不切换当前驱动。服务刚启用时显示 inactive 属正常现象，下次开机成功后应显示 active (exited)。若初始化失败或卡死，启动前写入的标记会阻止下次自动尝试。排查后在未加载模块的启动中执行 enable 可清除该标记。遇到启动问题，也可以在引导菜单临时给 Linux 内核命令行追加 `systemd.mask=w510-combo.service` 跳过服务。

## 手动使用和卸载

驱动共享供电，不能安全卸载。请在工作已保存、可接受中断且有备用有线网络时测试。首次使用应在旧驱动未加载的启动中运行。不要同时启动旧版 w510-wifi、蓝牙实验包、其他无线适配器或 hciattach。

```bash
sudo /usr/local/sbin/w510-combo status
sudo /usr/local/sbin/w510-combo start
sudo /usr/local/sbin/w510-combo logs
```

start 会准备 /run/w510-combo、加载模块、启动平台和 Wi-Fi。在启用蓝牙前会暂时阻止新建的 Wi-Fi 接口自动关联，可能断开刚建立的连接，退出时恢复该接口原有的自动连接开关。最终检查 4 Mbaud、流控、蓝牙地址和收发。只需 Wi-Fi 时可用 wifi 代替 start。两种模式本次启动只能选择一种。管理工具不会自动扫描、配对或将日志上传。

W510 上电前 GPOA19 高电平改为限频调试输出，唤醒边沿及极性未更改。status 显示 w510_bfg_wakes 中断累计值和串口计数。启动超时等错误继续保留。不要执行 rmmod -f。测试失败时查看 logs。卸载前先运行 `sudo bash autostart.sh disable` 并重启，确保联合模块未加载，运行 `sudo /usr/local/sbin/w510-combo uninstall`。这会删除安装时复制的本机数据和联合包文件，保留包外的原始数据和旧版驱动。

## 源码

基于 misaka-imouto/linux-l410 605608dcd74e7322e6609b9cb3bfedc17cdf089b 的 drivers/staging/hi110x 与 W510 0.2.3。串口适配参考 Linux v6.18.48 drivers/tty/serdev/serdev-ttyport.c 和 drivers/tty/serial/sc16is7xx.h。独立串口核心改编自 Linux stable v6.6.159 drivers/tty/serial/sc16is7xx.c。保留各文件的许可证和作者声明，见 LICENSE。
