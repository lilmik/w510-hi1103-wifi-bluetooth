"""Manually staged one-boot test. No module installation or persistent configuration."""
from pathlib import Path
import hashlib, os, platform, re, stat, subprocess, sys

base=Path(__file__).resolve().parent
run=Path('/run/w510-hi1103')
boot=Path('/sys/hisys/boot')
mod=Path('/sys/module/hi110x')
ep=Path('/sys/bus/pci/devices/0000:04:00.0')
board=Path('/sys/bus/platform/devices/HISI1103:00')
kernel=platform.release()
original='6.18.48-arm64-desktop-rolling'
module_path=base/'hi110x.ko' if kernel==original else base/f'cache/state/w510-hi110x/0.2.3/{kernel}/aarch64/module/hi110x.ko'
deps=('cfg80211','serdev','bluetooth')
files=('board.ini','bfgx_and_wifi_cfg','bfgx_cfg','wifi_cfg','RAM_VECTOR.bin','VECTORS.bin','WL_ITCM.bin','PLAT_RAM_EXCEPTION.bin')
os.environ['PATH']='/usr/sbin:/usr/bin:/sbin:/bin'
def require(ok,reason):
    if not ok: raise ValueError(reason)
def read(path):
    return path.read_text().strip()
def output(*args):
    return subprocess.check_output(args,text=True).strip()
def stations():
    # Confirm a registered station interface rather than a wiphy alone.
    text=output('iw','dev')
    found=set()
    for block in re.split(r'(?m)^\s*Interface ',text)[1:]:
        lines=block.splitlines()
        if lines and any(line.strip()=='type managed' for line in lines[1:]):
            name=lines[0].strip()
            if (Path('/sys/class/net')/name/'phy80211').exists():
                found.add(name)
    return found
def status():
    print('hi110x', '已加载' if mod.is_dir() else '未加载')
    for k in ('plat','wifi'):
        print(k,read(boot/k) if (boot/k).is_file() else '无节点')
    print('网卡', ' '.join(sorted(x.name for x in Path('/sys/class/net').iterdir())))
    print('无线 PHY', [x.name for x in Path('/sys/class/ieee80211').glob('*')])
def payload():
    hashes={name:h for h,name in (line.split() for line in read(base/'SHA256SUMS').splitlines())}
    bundle={}
    for rel in ['hi110x.ko','test.py']+['firmware/'+n for n in files]:
        p=base/rel
        require(not p.is_symlink() and p.is_file(),rel+' 文件类型异常')
        data=p.read_bytes()
        require(hashlib.sha256(data).hexdigest()==hashes[rel],rel+' 校验失败')
        if rel!='test.py': bundle[p.name]=data
    if kernel!=original:
        bundle['hi110x.ko']=module_path.read_bytes()
    cal=base/'calibration.bin'
    st=cal.lstat()
    require(stat.S_ISREG(st.st_mode) and not st.st_mode&0o077 and st.st_size==1548,'本机校准文件权限或长度错误')
    data=cal.read_bytes()
    require(hashlib.sha256(data).hexdigest()==read(base/'local-cal.sha256'),'本机校准文件不匹配')
    bundle['calibration.bin']=data
    return bundle
def preflight():
    require(platform.machine()=='aarch64' and kernel.endswith('-arm64-desktop-rolling'),'内核或架构不匹配')
    require(read(Path('/sys/class/dmi/id/product_name'))=='HUAWEIPGU-WBY0','机型不匹配')
    require(not mod.exists(),'hi110x 已加载，不重复启动。')
    require(read(board/'firmware_node/path')==r'\_SB_.WIFI' and not (board/'driver').exists(),'ACPI 节点不可用')
    require(not boot.exists() and not run.exists(),'已有加载记录或节点，请查看 status，勿重复加载')
    require(not (ep/'driver').exists() and read(ep/'power_state')=='D0','PCI 设备已绑定或未处于 D0')
    rp=ep.resolve().parent
    require(rp.name=='0000:00:0c.0' and read(rp/'vendor')=='0x19e5' and read(rp/'device')=='0xa120','桥不匹配')
    require([read(ep/k) for k in ('vendor','device','revision')]==['0x19e5','0x1103','0x02'],'PCI 型号不匹配')
    require(output('findmnt','-n','-o','FSTYPE','-T','/run')=='tmpfs','/run 非 tmpfs')
    require(read(Path('/proc/sys/kernel/modules_disabled'))=='0','禁止模块加载')
    for p,s in [('/sys/kernel/security/lockdown','[none]'),('/sys/module/module/parameters/sig_enforce','N')]:
        if os.access(p,os.R_OK): require(s in read(Path(p)),'当前策略不支持未签名模块')
    bundle=payload()
    require(output('modinfo','-F','vermagic',module_path).split()[0]==kernel,'模块版本不符')
    for dep in deps: subprocess.run(['modprobe','-n',dep],check=True)
    print('通过预检：机型、PCI、ACPI、依赖、临时模块、8 个固件文件和本机校准副本。')
    return bundle
def staged():
    require(mod.is_dir() and run.is_dir() and not run.is_symlink() and run.stat().st_uid==0,'未找到本次临时模块')
    require(read(run/'session')==read(Path('/proc/sys/kernel/random/boot_id')),'不是本次启动的测试')
    require(read(mod/'srcversion')==output('modinfo','-F','srcversion',run/'hi110x.ko'),'模块来源不符')
    for k,v in dict(autoboot='N',bt='N',w510_snapshot='Y',w510_enable='Y').items():
        require(read(mod/'parameters'/k)==v,k+' 参数不匹配')
    for name,data in payload().items():
        require((run/name).read_bytes()==data,'暂存文件已变化')
def load():
    bundle=preflight()
    run.mkdir(mode=0o700)
    for name,data in bundle.items():
        with (run/name).open('xb') as f: f.write(data)
    (run/'session').write_text(read(Path('/proc/sys/kernel/random/boot_id')))
    for dep in deps: subprocess.run(['modprobe',dep],check=True)
    print('仅加载模块，不触发平台和 Wi-Fi 初始化。',flush=True)
    subprocess.run(['insmod',run/'hi110x.ko','w510_enable=1','w510_snapshot=1','autoboot=0','bt=0','ssi_dump=0'], check=True)
    staged()
    status()
    require(read(boot/'plat')==read(boot/'wifi')=='uninit','初始状态异常，请停止')
def start(name):
    staged()
    expected=('uninit','uninit') if name=='plat' else ('running','uninit')
    require((read(boot/'plat'),read(boot/'wifi'))==expected,'阶段不匹配，停止')
    before=stations() if name=='wifi' else set()
    with (run/('attempt-'+name)).open('x') as f: f.write('started')
    print('即将初始化',name,'，本次启动仅尝试一次。',flush=True)
    (boot/name).write_text('init\n')
    result=read(boot/name)
    status()
    require(result=='running',name+' 初始化失败，请停止并保留日志')
    if name=='wifi':
        new=stations()-before
        require(new,'驱动返回 running，但没有新注册的 managed 接口。请保留日志。')
        print('新增无线客户端接口',sorted(new),'，还需确认扫描和连接。')
def main():
    os.umask(0o077)
    op=sys.argv[1:] or ['check']
    require(len(op)==1 and op[0] in ('verify','check','load','plat','wifi','status','logs'),'用法 check | load | plat | wifi | status | logs')
    name=op[0]
    if name=='verify':
        payload()
        require(output('modinfo','-F','vermagic',module_path).split()[0]==kernel,'模块版本不符')
        print('0.2.3 模块、固件和本机校准副本离线校验通过。')
        return
    if name=='check': preflight(); return
    if name=='status': status(); return
    require(os.geteuid()==0,'需要 sudo')
    if name=='logs':
        for line in output('dmesg','--color=never').splitlines():
            if re.search('hi110|w510|hisi110|oal_|wlan|hcc_|04:00.0|hisys|firmware download|pcie_edma|Oops:|Call trace:',line,re.I):
                print(re.sub(r'(?i)(?:[0-9a-f]{2}:){5}[0-9a-f]{2}|\b[0-9a-f]{12}\b','[redacted]',line))
    elif name=='load': load()
    else: start(name)
if __name__=='__main__':
    try: main()
    except (ValueError,OSError,KeyError,subprocess.CalledProcessError) as e:
        sys.exit(f'已停止：{e}')
