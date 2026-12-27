#!/usr/bin/python3 -I
"""Offline extraction from a local W510 EEPROM image. Never opens device nodes."""
import os, re, runpy, sys
from pathlib import Path
lib=runpy.run_path(str(Path(__file__).resolve().with_name('w510.py')))
def extract(blob):
    if len(blob) not in (32768,33280) or blob[32768:]!=blob[:len(blob)-32768]:
        raise ValueError('需要 32 KiB 镜像，或追加 512 字节重复区的 33280 字节镜像')
    ring=blob[:32768]*2
    valid=[]
    for m in re.finditer(b'pa2ga0=',ring[:32768+6]):
        i=m.start()
        if i>=32768:continue
        wlan=ring[i+0x1080:i+0x108c]
        bt=ring[i+0x1100:i+0x110c]
        try:valid.append(lib['check_board'](ring[i:i+1536]+wlan,wlan+bt))
        except ValueError:continue
    if len(valid)!=1:raise ValueError('不能唯一确认已知校准布局，未输出')
    return valid[0]
if __name__=='__main__':
    os.umask(0o077)
    if len(sys.argv)!=3:sys.exit('用法 python3 -I board.py 本机EEPROM备份 新目录')
    try:
        data=extract(lib['file'](Path(sys.argv[1])))
        dst=Path(sys.argv[2])
        dst.mkdir(mode=0o700)
        lib['put'](dst,data)
        print('已生成私有副本。请勿分享。')
    except (OSError,ValueError) as e:sys.exit(str(e))
