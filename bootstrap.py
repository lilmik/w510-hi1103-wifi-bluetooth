"""First install only. No EEPROM writes, address scans or raw dumps."""
import hashlib
import io
from pathlib import Path
import runpy
import tarfile
import time
import urllib.request

BASE = Path(__file__).resolve().parent
lib = runpy.run_path(str(BASE / 'w510.py'))
need, read = lib['need'], lib['read']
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
            content = lib['prepared_file'](path.name, archive.extractfile(entry).read())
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
