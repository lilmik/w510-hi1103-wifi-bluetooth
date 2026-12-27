"""Extract W510 WLAN records from an existing local dump, never a device node."""
import argparse
import os
from pathlib import Path
import re
import stat

KEYS = (b'pa2ga0', b'pa5ga0', b'pa2gccka0', b'pa2gccka1', b'pa2ga1',
        b'pa5ga1', b'pa5glowa0', b'pa5glowa1', b'pa2g40a0', b'pa2g40a1')


def extract(blob):
    candidates = []
    for m in re.finditer(b'pa2ga0=', blob):
        pos = m.start()
        wlan = blob[pos:pos+1536]
        if len(wlan) != 1536:
            continue
        if not all(re.fullmatch(key + rb'=-?\d+(?:,-?\d+)*;\xff*', wlan[i*128:(i+1)*128])
                   for i, key in enumerate(KEYS)):
            continue
        mac = blob[pos+0x1080:pos+0x1080+12]
        if re.fullmatch(rb'[0-9a-fA-F]{12}', mac) and int(mac,16) and not int(mac[:2],16) & 1:
            candidates.append(wlan + mac)
    if len(candidates) != 1:
        raise ValueError('Expected exactly one matching W510 WLAN and MACWLAN layout')
    return candidates[0]


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('dump', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    try:
        p = args.dump.resolve(strict=True)
        s = p.stat()
        if (not stat.S_ISREG(s.st_mode) or p.parts[1] in ('dev','sys','proc')
                or not 0 < s.st_size <= 16*1024*1024):
            raise ValueError('Use an offline binary backup up to 16 MiB')
        data = extract(p.read_bytes())
        with args.output.open('xb') as f:
            f.write(data)
        print('Extracted 1548 bytes. Confirm the dump belongs to this board.')
    except (OSError, ValueError) as e:
        parser.exit(1, f'Extraction stopped: {e}\n')
