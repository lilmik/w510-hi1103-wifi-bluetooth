# 华为擎云 W510 Hi1103 Wi-Fi 与蓝牙 v0.4.0

适用于 ARM64 HUAWEIPGU-WBY0、HISI1103、PCIe 19e5:1103 rev 02、SPI0.COM2 SC16IS750 和 ACPI I2C1。内核模块为 `hi1103_wifi_bt`，管理命令和 systemd 服务为 `w510-hi1103-wifi-bluetooth`。

**v0.4.0 正式版已通过华为擎云 W510 实机验证。** 在 Deepin 25 ARM64（内核 `6.18.48-arm64-desktop-rolling`）上，重启后驱动自动加载，5 GHz Wi-Fi 联网和蓝牙使用正常。

## 安装

请准备有线网络、Python 3.9+、Bash、DKMS、make、GCC、kmod、coreutils、util-linux、iproute2、iw、NetworkManager、BlueZ、CA 证书和当前内核开发包。系统应启用 ACPI、PCI、I²C、SPI、REGMAP_SPI、SERIAL_CORE、SERIAL_DEV_BUS、CFG80211、BT、NVMEM 和模块支持。安装器不会更改软件源或自行安装系统依赖。

```bash
git clone https://github.com/lilmik/w510-hi1103-wifi-bluetooth.git
cd w510-hi1103-wifi-bluetooth
bash install.sh --check
sudo bash install.sh
```

预检不下载、不读取 EEPROM。安装时自动下载并校验八个 Hi1103 固件文件，构建私有 DKMS 模块。systemd 下默认启用下次开机启动。不会立即加载、卸载正在使用的模块或主动重启。需要手动启动可追加 `--no-autostart`。安装后请保存工作并重启。

- 默认从 [v0.3.0 固件附件](https://github.com/lilmik/w510-hi1103-wifi-bluetooth/releases/download/v0.3.0/w510-hi1103-firmware-2.6.6.tar.gz) 下载，核验固定 SHA-256，转换旧配置路径后再逐文件核验。也可传 `--firmware /path/to/firmware` 指定解压目录或 UOS 1042 L410 的 vendor 上级目录。原厂固件标为 non-free，驱动许可证不覆盖固件。
- 有旧版 `w510-combo` 时，先用旧版安装包执行 `sudo bash autostart.sh disable`，重启后运行 `sudo /usr/local/sbin/w510-combo uninstall`。保留原始私有备份。不要强制卸载。
- 每次加载时从 I2C1 的 0x54 顺序读取，验证周期、唯一记录、校准字段及两个地址。只在内存中缓存，不扫描总线，不写 EEPROM。未找到可用数据时停止。若需要旧快照模式，安装时指定 `--board /path/to/private`，目录内必须有本机的 calibration.bin 和 bt.pair，权限 0600。不要上传或跨机器复制。
- 缺少系统控制器驱动时，按目标内核配置构建 W510 专用 DesignWare 辅助模块。默认使用 /usr/local/lib/w510-hi1103-wifi-bluetooth/cache 下的私有 DKMS 树，不显示在全局 dkms status 中。安装新内核及头文件后，首次启动会按需重编译。可提前执行 `sudo /usr/local/sbin/w510-hi1103-wifi-bluetooth build 内核完整版本号`。请保留可用的旧内核。要求模块签名的系统需要受信任的 DKMS 签名证书。

## 验证与恢复

```bash
systemctl is-enabled w510-hi1103-wifi-bluetooth.service
sudo /usr/local/sbin/w510-hi1103-wifi-bluetooth status
sudo journalctl -b -u w510-hi1103-wifi-bluetooth.service
```

启动完成后服务应为 active (exited)。status 检查 PHY 地址，安装 ethtool 后还可核对接口永久地址。网络管理器可能随机化当前地址。蓝牙初始化时会短暂阻止新 Wi-Fi 接口自动连接，然后恢复。若手动运行，用 `sudo /usr/local/sbin/w510-hi1103-wifi-bluetooth start`，只启动 Wi-Fi 可改用 `wifi`，每次开机只能选一次。

若启动被中断，保护标记会阻止下次自动重试。可在引导菜单临时添加 `systemd.mask=w510-hi1103-wifi-bluetooth.service` 跳过服务。排查后在未加载驱动的启动中运行 `sudo bash autostart.sh enable`。卸载前在本版目录执行 `sudo bash autostart.sh disable` 并重启，再运行 `sudo /usr/local/sbin/w510-hi1103-wifi-bluetooth uninstall`。

## 验证范围和来源

在上述 W510（HUAWEIPGU-WBY0）上完成了以下验证。

| 项目 | 实测结果 |
| --- | --- |
| 安装与开机启动 | 私有 DKMS 构建及签名成功。重启后 systemd 自动启动服务，退出码为 0，加载的模块与正式版构建一致。 |
| EEPROM | 驱动加载时直接读取本机射频校准数据和设备地址，无需预先保存快照。 |
| Wi-Fi | `wlan0` 连接 5 GHz 网络并获得 IP 地址，联网正常。 |
| PHY 地址 | `phy0` 不再显示全零，其地址与 `wlan0` 永久地址及主板出厂 Wi-Fi 地址一致。 |
| 蓝牙 | BlueZ 识别并启用 `hci0`，蓝牙地址与主板出厂地址一致，实际使用正常。 |

6.6.159 和 7.3.0 仅通过 ARM64 离线编译与符号版本校验。其他主板批次、休眠恢复和长期稳定性尚未系统验证。详见 [测试记录](TESTS.txt)。离线测试可运行 `python3 -I tests/check.py`。

基于 misaka-imouto/linux-l410 605608dcd74e7322e6609b9cb3bfedc17cdf089b 的 drivers/staging/hi110x 和 W510 v0.3.1。串口与 I²C 辅助代码来自 Linux stable v6.18.48 和 v6.6.159。保留各文件的作者及许可声明，见 LICENSE。
