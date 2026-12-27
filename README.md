# 华为擎云 W510 Hi1103 Wi-Fi 与蓝牙

安装器 v0.3.1，内核驱动仍为 v0.3.0。适用于 ARM64 HUAWEIPGU-WBY0，要求 ACPI HISI1103、PCIe 19e5:1103 rev 02、SPI0.COM2 SC16IS750 和匹配的主板拓扑。已安装 v0.3.0 的用户无需重装。

## 新机器安装

请先接入有线网络，保存工作，确认当前没有运行旧版无线驱动。需要 Git、Python 3.9+、Bash、DKMS、make、GCC、kmod、coreutils、util-linux、iproute2、iw、NetworkManager、BlueZ、CA 证书和当前内核对应的开发包。Debian 系一般用 linux-headers，Fedora 系用 kernel-devel。安装器不会自行改动发行版软件源或安装系统依赖。

```bash
git clone https://github.com/lilmik/w510-hi1103-wifi-bluetooth.git
cd w510-hi1103-wifi-bluetooth
sudo bash install.sh
```

安装器会核对机型与内核，下载并校验八个固件文件，从本机 EEPROM 只读提取校准数据和两个设备地址，然后用 DKMS 编译。成功后手动重启。systemd 下默认启用下次开机启动，需要 NetworkManager 和 bluetooth 服务。安装过程不会主动加载无线驱动或重启。已安装时拒绝覆盖。

- 只检查环境可用 `bash install.sh --check`。不提权、不下载、不打开总线。通过预检不能保证 EEPROM 可读。
- 只安装、不开机启动可用 `sudo bash install.sh --no-autostart`。没有 systemd 时默认手动启动。
- 安装后查看 `sudo /usr/local/sbin/w510-combo status`。故障恢复见下文。旧版 [Wi-Fi 单独驱动](https://github.com/lilmik/w510-hi1103-wifi-bluetooth/releases/tag/v0.2.3) 不可与本版同时加载。

## 本机数据如何使用

编译不依赖地址和射频数据。首次安装优先复用系统 I²C 驱动；缺少时按当前内核头文件临时编译辅助模块。仅匹配 HISI02A2:01 对应的 I2C1，动态识别适配器编号，只对 0x54 做顺序读取，不扫描、不写 EEPROM、不强占已绑定的客户端。读取会推进设备内部指针。检查 32 KiB 周期、唯一布局、十项射频记录及地址格式。验证失败时停止，不猜测数据。临时编译的模块只在本次采集使用，退出时逆序卸载。系统提供的模块由系统管理。

完整读数仅在内存中处理。安装器将 1536 字节射频记录和 Wi-Fi 地址保存为 `calibration.bin`，将 Wi-Fi 和蓝牙地址保存为 `bt.pair`，位于 `/usr/local/lib/w510-combo/private`，权限 0600。每次启动从私有副本准备运行文件。内核模块加载时读取校准和 Wi-Fi 地址，开启蓝牙 HCI 前从地址对中核对 Wi-Fi 地址并读取蓝牙地址。正常开机和内核升级不需要再次读取 EEPROM。不要上传或跨机器复制这两个文件。

## 离线安装和备份

以下两个参数相互独立，可只指定其中一个。

- `--firmware /path/to/firmware` 跳过下载。可指定[已适配固件](https://github.com/lilmik/w510-hi1103-wifi-bluetooth/releases/download/v0.3.0/w510-hi1103-firmware-2.6.6.tar.gz)解压目录或 UOS 1042 L410 的 vendor 上级目录。默认下载包有固定 SHA-256，并逐文件校验。原厂固件标为 non-free，驱动源码许可不覆盖固件。
- `--board /path/to/private` 使用本机已有的两个私有文件，完全跳过 I²C。已有原始 EEPROM 备份可以先运行 `python3 -I board.py /path/to/eeprom.bin /path/to/new-private-dir`。不支持的控制器配置、要求签名且缺少系统 I²C 模块等情况可走此路径。请勿关闭安全启动。

```bash
bash install.sh --check --firmware /path/to/firmware --board /path/to/private
sudo bash install.sh --firmware /path/to/firmware --board /path/to/private
```

## 验证范围

Deepin 25 ARM64 6.18.48 的原分步流程已实测 EEPROM 读取、5 GHz 联网和蓝牙扫描。新版自动采集流程已做离线测试，尚未在另一台 W510 验证。不同主板批次、开机自动初始化、蓝牙配对、音频和休眠恢复仍需实测。系统内核需启用 ARM64、ACPI、PCI、SPI、REGMAP_SPI、SERIAL_CORE、SERIAL_DEV_BUS、BT、CFG80211、模块支持，并提供 Module.symvers。自动采集还需要内核 I²C 支持。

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

首次安装辅助模块源自 Linux stable 的 [v6.18.48](https://github.com/gregkh/linux/tree/v6.18.48/drivers/i2c) 和 [v6.6.159](https://github.com/gregkh/linux/tree/v6.6.159/drivers/i2c)，外部构建使用独立 Makefile，平台探测仅允许 HISI02A2:01。6.6 路径使用系统提供的 DesignWare 核心。测试可运行 `python3 -I tests/first_install.py`。
