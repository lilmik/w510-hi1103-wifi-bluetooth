"""Kbuild: inspect target headers, never uname or the running kernel."""
import sys,re
from pathlib import Path
src,out=map(Path,sys.argv[1:])
def header(f):
    return (src/'include'/f).read_text()
flags=['-DW510_BUILD']
def flag(test,name):
    if test: flags.append('-DW510_'+name)
ser=header('linux/serdev.h')
flag(re.search(r'int\s*\(\*receive_buf\)',ser),'RX_INT')
flag(re.search(r'int\s*\(\*write_buf\)',ser),'TX_INT')
flag(re.search(r'serdev_controller_alloc\([^;]*?,\s*size_t\s*\);',ser) and
     re.search(r'serdev_controller_alloc\(([^;]+)\);',ser)[1].count(',')==1,'OLD_CTRL')
flag('(*remove_new)' in header('linux/platform_device.h'),'REMOVE_NEW')
cfg=header('net/cfg80211.h')
flag('punct_bitmap' in re.search(r'void cfg80211_ch_switch_notify\(([^;]+)\);',cfg)[1],'PUNCT')
flag('radio_idx' in re.search(r'\(\*set_wiphy_params\)\(([^;]+)\);',cfg)[1],'RADIO')
flag('struct cfg80211_ap_update' in cfg,'AP_UPDATE')
def args(op):
    return re.search(r'\(\*'+op+r'\)\(([^;]+)\);',cfg)[1]
flag('struct wireless_dev' in args('add_key'),'WDEV_KEYS')
flag('struct wireless_dev' in args('add_station'),'WDEV_STA')
flag('void cfg80211_new_sta(struct wireless_dev' in cfg,'WDEV_NOTIFY')
flag('rx_addr' in args('remain_on_channel'),'ROC_RX')
flag(re.search(r'u64\s+cookie',args('remain_on_channel')),'ROC_VALUE')
flag(re.search(r'u64\s+cookie',args('mgmt_tx')),'TX_VALUE')
syms=(out/'Module.symvers').read_text()
flag(not re.search(r'\bsc16is7xx_probe\b',syms),'LOCAL_SC')
flag('MODULE_INFO(import_ns, __stringify' in header('linux/module.h'),'TOKEN_NS')
flag('skb_unclone_full(' in header('linux/skbuff.h'),'UNCLONE_FULL')
flag('enum nl80211_key_type' in args('add_key'),'KEY_TYPE')
flag(not re.search(r'^\s*int\s+\(\*ndo_do_ioctl\)',header('linux/netdevice.h'),re.M),'NO_DO_IOCTL')
print(' '.join(flags))
