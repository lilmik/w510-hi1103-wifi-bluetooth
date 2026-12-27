"""Offline tests for the exact kernel address helper and circular EEPROM parser."""
import runpy, subprocess, tempfile
from pathlib import Path
base=Path(__file__).resolve().parents[1]
src=base/'src/w510-hi1103-wifi-bluetooth-0.4.0'
driver=(src/'w510_platform.c').read_text()
helper=driver[driver.index('int w510_phy_address('):driver.index('int w510_eeprom(')]
wal=(src/'wifi/wal/wal_linux_cfg80211.c').read_text().split('uint32_t wal_cfg80211_init(void)',1)[1]
assert wal.index('w510_phy_address(pst_wiphy->perm_addr)') < wal.index('oal_wiphy_register(pst_wiphy)')
common=(base/'tests/ring.c').read_text().split('#include "w510_ring.h"')[0]
spec=common+"""
#define ETH_ALEN 6
typedef unsigned char u8;
static struct { bool valid; u8 mac[12]; } cal;
"""+helper+"""
int main(void) {
    unsigned char out[6] = { 0 };
    assert(w510_phy_address(out) == -ENODATA);
    cal.valid = true;
    const char *invalid[] = {"000000000000","FFFFFFFFFFFF","030000000001","zz0011223344"};
    for (int i=0;i<4;i++) {
        memcpy(cal.mac,invalid[i],12);
        assert(w510_phy_address(out) == -ENODATA);
    }
    memcpy(cal.mac,"02aB01234567",12);
    assert(!w510_phy_address(out));
    unsigned char expected[]={2,171,1,35,69,103};
    assert(!memcmp(out,expected,6));
    return 0;
}
"""
with tempfile.TemporaryDirectory() as td:
    d=Path(td)
    (d/'phy.c').write_text(spec)
    def build(path):
        subprocess.run(['gcc','-std=c11','-Wall','-Werror','-O2','-I',src,path,'-o',d/path.stem],check=True)
        return d/path.stem
    subprocess.run([build(d/'phy.c')],check=True)
    print('PASS permanent address conversion, invalid input and registration order',flush=True)
    keys=b'pa2ga0 pa5ga0 pa2gccka0 pa2gccka1 pa2ga1 pa5ga1 pa5glowa0 pa5glowa1 pa2g40a0 pa2g40a1'.split()
    sample=b''.join((k+b'=1,-2,3;').ljust(128,b'\xff') for k in keys).ljust(1536,b'\xff')
    subprocess.run([build(base/'tests/ring.c')],input=sample+b'020000000001020000000002',check=True)
