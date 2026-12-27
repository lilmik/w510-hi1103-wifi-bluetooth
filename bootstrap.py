"""First install only. No EEPROM writes, address scans or raw dumps."""
import contextlib
import fcntl
import hashlib
import io
import os
from pathlib import Path
import re
import resource
import runpy
import shutil
import stat
import tarfile
import tempfile
import time
import urllib.request

BASE = Path(__file__).resolve().parent
board = runpy.run_path(str(BASE / 'board.py'))
lib = board['lib']
need, read = lib['need'], lib['read']
CTL = Path('/sys/devices/platform/HISI02A2:01')
MODULES = Path('/sys/module')
BUS = Path('/sys/bus/i2c/devices')
CHAR = Path('/sys/class/i2c-dev')
SECURITY = (('/sys/kernel/security/lockdown', '[none]'),
            ('/sys/module/module/parameters/sig_enforce', 'N'))
NAME = 'w510-hi1103-firmware-2.6.6'
URL = 'https://github.com/lilmik/w510-hi1103-wifi-bluetooth/releases/download/v0.3.0/' + NAME + '.tar.gz'
DIGEST = 'fa8c60d71e5f415b2efc583ef24b6ba5681a8e55ee54450f495777420532a4ce'


def unpack(blob):
    need(hashlib.sha256(blob).hexdigest() == DIGEST, '固件包 SHA-256 不匹配')
    data = {}
    with tarfile.open(fileobj=io.BytesIO(blob), mode='r:gz') as archive:
        for digest, path in lib['records']('prepared.sha256'):
            entry = archive.getmember(NAME + '/' + path.name)
            need(entry.isfile() and 0 < entry.size < 2**21, '固件条目异常')
            content = archive.extractfile(entry).read()
            need(lib['hashof'](content) == digest, '固件校验失败 ' + path.name)
            data[path.name] = content
    need(len(data) == 8, '固件清单异常')
    return data


def download():
    print('正在从 GitHub 下载 Hi1103 固件 2.6.6', flush=True)
    for attempt in range(3):
        try:
            with urllib.request.urlopen(URL, timeout=40) as response:
                need(response.geturl().startswith('https://'), '固件重定向异常')
                return unpack(response.read(2**21))
        except OSError as exc:
            if attempt == 2:
                raise ValueError('下载失败，请解压固件并指定 --firmware 目录。' + str(exc)) from exc
            time.sleep(2)


def collect(reader):
    blocks = []
    for _ in range(65):
        chunk = reader(512)
        need(len(chunk) == 512, 'EEPROM 短读，停止')
        blocks.append(chunk)
    need(blocks[0] == blocks[-1], '未确认 EEPROM 32 KiB 周期')
    return board['extract'](b''.join(blocks))


def guard():
    lib['model']()
    need(not any(p.exists() for p in (lib['OLD'], lib['MOD'], lib['RUN'], lib['BOOT'])),
         '请在未启动无线驱动时安装，或指定 --board 本机备份')
    need(read(CTL / 'firmware_node/path') == r'\_SB_.I2C1' and
         read(CTL / 'firmware_node/hid') == 'HISI02A2', '未确认 W510 I2C1')
    if (CTL / 'driver').exists():
        need((CTL / 'driver').resolve().name == 'i2c_designware', 'I2C1 驱动不匹配')


def adapter():
    guard()
    need((CTL / 'driver').resolve(strict=True).name == 'i2c_designware', '控制器未绑定')
    found = [p for p in CTL.glob('i2c-*') if re.fullmatch(r'i2c-\d+', p.name)]
    need(len(found) == 1, 'I2C1 适配器不唯一')
    dev = found[0]
    num = int(dev.name[4:])
    need((BUS / dev.name).resolve(strict=True) == dev, 'I2C1 映射异常')
    need(not os.path.lexists(BUS / f'{num}-0054') and not (dev / f'{num}-0054').exists(),
         '0x54 已有内核客户端，请使用 --board 本机备份')
    return dev, num


def read_board():
    dev, num = adapter()
    node = Path('/dev') / dev.name
    for _ in range(30):
        if node.exists():
            break
        time.sleep(.1)
    fd = os.open(node, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        st = os.fstat(fd)
        need(stat.S_ISCHR(st.st_mode) and st.st_rdev == os.makedev(89, num)
             and adapter() == (dev, num), 'I2C1 设备号或映射变化')
        fcntl.ioctl(fd, 0x0703, 0x54)  # I2C_SLAVE, never FORCE
        return collect(lambda n: os.read(fd, n))
    finally:
        os.close(fd)


def configured(config, key):
    return re.search(r'^#define CONFIG_I2C_' + key + r'(?:_MODULE)? 1$', config, re.M)


def load_helpers(tree, kernel, work, stack):
    config = read(tree / 'include/generated/autoconf.h')
    dw = not (CTL / 'driver').exists()
    char = not CHAR.exists()
    if dw and configured(config, 'DESIGNWARE_PLATFORM'):
        lib['invoke']('modprobe', 'i2c_designware_platform')
        need((CTL / 'driver').exists(), '系统控制器驱动未能绑定 I2C1')
        dw = False
    if char and configured(config, 'CHARDEV'):
        lib['invoke']('modprobe', 'i2c_dev')
        char = False
    if not dw and not char:
        return
    for path, allowed in SECURITY:
        if Path(path).exists():
            need(allowed in read(Path(path)), '临时模块未签名，请使用系统 I²C 或 --board')
    old = kernel.startswith('6.6.')
    names = []
    if dw:
        need(bool(configured(config, 'DESIGNWARE_CORE')) == old, '不支持此 DesignWare 核心配置')
        if old:
            lib['invoke']('modprobe', 'i2c_designware_core')
        else:
            names.append('i2c-designware-core')
        names.append('i2c-designware-platform')
    if char:
        names.append('i2c-dev')
    src = BASE / 'bootstrap' / ('i2c66' if old else 'i2c')
    for p in src.iterdir():
        if p.name == 'Makefile' or p.suffix in ('.c', '.h'):
            shutil.copyfile(p, work / p.name)
    lib['invoke']('make', '-C', tree, 'M=' + str(work), 'W510_DW=' + str(int(dw)),
                  'W510_CHAR=' + str(int(char)), '-j3', 'modules')
    for name in names:
        guard()
        module = work / (name + '.ko')
        key = name.replace('-', '_')
        need(not (MODULES / key).exists() and lib['output']('modinfo', '-F', 'name', module) == key
             and lib['output']('modinfo', '-F', 'vermagic', module).split()[0] == kernel,
             '临时模块冲突或内核不匹配')
        lib['invoke']('insmod', module)
        stack.callback(lib['invoke'], 'rmmod', key)


def capture(tree, kernel):
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    guard()
    with tempfile.TemporaryDirectory(dir='/run', prefix='w510-read-') as tmp, contextlib.ExitStack() as stack:
        load_helpers(tree, kernel, Path(tmp), stack)
        print('只读提取本机 I2C1 / 0x54，原始内容不落盘', flush=True)
        return read_board()
