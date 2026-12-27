#!/usr/bin/env python3
"""Stage a local-only Deepin installer from verified firmware and per-board data."""
import argparse
import hashlib
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parent
KERNEL = '6.18.48-arm64-desktop-rolling'
VERSION = '0.2.3'
MODULE_SHA = '841609cbe7ee3089e92e31bdfefd1acf754832a376d134762e37d4d9020077c4'


def digest(data):
    return hashlib.sha256(data).hexdigest()


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def firmware(source, dest):
    dest.mkdir()
    for line in (ROOT / 'firmware.sha256').read_text().splitlines():
        expected, rel = line.split()
        file = source / rel
        data = file.read_bytes()
        check(digest(data) == expected, f'Firmware revision mismatch: {file.name}')
        name = file.name
        if name.endswith('.ini'):
            check(b'board_info.wlan_download_channel=pcie' in data, 'Expected PCIe')
            data = data.replace(b'[HOST_PLAT]', b'[HOST_PLAT]\nwlan_wakeup_host_have_reverser=1')
            name = 'board.ini'
        elif name.endswith('_cfg'):
            data = data.replace(b'/vendor/firmware/hi1103/pilot/', b'/run/w510-hi1103/')
        (dest / name).write_bytes(data)


def prepare(args):
    out = ROOT / 'out'
    check(not out.exists(), 'out already exists. Move it aside before preparing another installer.')
    file = args.calibration
    st = file.lstat()
    check(stat.S_ISREG(st.st_mode) and st.st_size == 1548 and not st.st_mode & 0o077,
          'Expected a private regular 1548-byte calibration file (chmod 600)')
    data = file.read_bytes()
    check(data.startswith(b'pa2ga0=') and data[256:].startswith(b'pa2gccka0='), 'Invalid WLAN layout')
    mac = data[1536:]
    check(re.fullmatch(rb'[0-9A-Fa-f]{12}', mac) and int(mac, 16) and not int(mac[:2], 16) & 1,
          'Invalid MACWLAN record')
    if args.module:
        module = args.module
        check(digest(module.read_bytes()) == MODULE_SHA, 'Not the v0.2.3 release module')
    else:
        module = ROOT / f'cache/state/w510-hi110x/{VERSION}/{KERNEL}/aarch64/module/hi110x.ko'
    release = subprocess.check_output(['modinfo', '-F', 'vermagic', module], text=True).split()[0]
    check(release == KERNEL, 'Wrong module kernel release')
    with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
        stage = Path(tmp) / 'package'
        stage.mkdir()
        firmware(args.firmware_root, stage / 'firmware')
        (stage / 'local-cal.sha256').write_text(digest(data) + '\n')
        shutil.copyfile(module, stage / 'hi110x.ko')
        for f in ['install.py', 'manage', 'test.py', 'build.sh']:
            shutil.copyfile(ROOT / f, stage / f)
        shutil.copytree(ROOT / 'src', stage / 'src', ignore=shutil.ignore_patterns(
            '*.ko', '*.o', '*.cmd', '*.mod', '*.mod.c', 'Module.symvers', 'modules.order'))
        manifest = ''.join(f'{digest(p.read_bytes())}  {p.relative_to(stage)}\n'
                           for p in sorted(stage.rglob('*')) if p.is_file())
        (stage / 'SHA256SUMS').write_text(manifest)
        stage.rename(out)
    print('Prepared out/. Keep it private. No driver has been loaded.')


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('firmware_root', type=Path, help='Directory containing vendor/')
    parser.add_argument('calibration', type=Path)
    parser.add_argument('--module', type=Path, help='Use the verified Release .ko instead of the DKMS build')
    try:
        prepare(parser.parse_args())
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f'Preparation failed: {exc}\n')
