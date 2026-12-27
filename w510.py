#!/usr/bin/python3 -I
"""W510 Hi1103 Wi-Fi and Bluetooth: explicit activation only. No live unload or power-cycle."""
import argparse, fcntl, runpy, hashlib, os, platform, re, shutil, stat, subprocess, sys, tempfile, time
from pathlib import Path

os.environ.update(PATH='/usr/sbin:/usr/bin:/sbin:/bin',LC_ALL='C')
BASE=Path(__file__).resolve().parent
DEST=Path('/usr/local/lib/w510-hi1103-wifi-bluetooth')
CMD=Path('/usr/local/sbin/w510-hi1103-wifi-bluetooth')
NAME='w510-hi1103-wifi-bluetooth'
VERSION='0.4.0'
SRC=NAME+'-'+VERSION
MODULE='hi1103_wifi_bt'
K=platform.release()
RUN=Path('/run/hi1103-wifi-bt')
BOOT=Path('/sys/hisys/boot')
MOD=Path('/sys/module')/MODULE
OLD=Path('/sys/module/hi110x')
LEGACY=Path('/sys/module/w510_hi110x')
SPI=Path('/sys/bus/spi/devices/spi-SC16IS750:01')
PCI=Path('/sys/bus/pci/devices/0000:04:00.0')
BOARD=Path('/sys/bus/platform/devices/HISI1103:00')
NET=Path('/sys/class/net')
PS=Path('/sys/hi110x_ps')
SYS_SRC=Path('/usr/src')/SRC
def need(ok,msg):
    if not ok: raise ValueError(msg)
def read(p): return p.read_text().strip()
def invoke(*args):
    subprocess.run(args,check=True)
def output(*args):
    return subprocess.check_output(args,text=True,timeout=20).strip()
def hashof(data): return hashlib.sha256(data).hexdigest()
def file(p,private=False):
    st=p.lstat()
    need(stat.S_ISREG(st.st_mode) and st.st_size<=32*1024*1024,'文件类型或大小异常 '+p.name)
    need(not private or not st.st_mode&0o077,'请将 '+p.name+' 权限设为 600')
    return p.read_bytes()
def records(name):
    return [(key,Path(rel)) for key,rel in (x.split() for x in read(BASE/name).splitlines())]
def prepared_file(name,data):
    # v0.3.0 firmware archives embed the previous runtime path.
    if name.endswith('_cfg'):
        return data.replace(b'/run/w510-combo/', b'/run/hi1103-wifi-bt/')
    return data
def firmware(folder):
    prepared=(folder/'board.ini').is_file()
    out={}
    for digest,rel in records('prepared.sha256' if prepared else 'firmware.sha256'):
        name=rel.name
        data=file(folder/rel)
        if prepared: data=prepared_file(name,data)
        need(hashof(data)==digest,'固件版本或校验不匹配 '+name)
        if not prepared:
            if name.endswith('.ini'):
                name='board.ini'
                data=data.replace(b'[HOST_PLAT]',b'[HOST_PLAT]\nwlan_wakeup_host_have_reverser=1')
            elif name.endswith('_cfg'):
                data=data.replace(b'/vendor/firmware/hi1103/pilot/',b'/run/hi1103-wifi-bt/')
        out[name]=data
    for digest,rel in records('prepared.sha256'):
        need(hashof(out[rel.name])==digest,'转换后固件校验失败 '+rel.name)
    return out
def check_board(cal,pair):
    need(len(cal)==1548 and len(pair)==24 and cal[-12:]==pair[:12], 'WLAN 和 BT 副本不匹配')
    for i,key in enumerate(b'pa2ga0 pa5ga0 pa2gccka0 pa2gccka1 pa2ga1 pa5ga1 pa5glowa0 pa5glowa1 pa2g40a0 pa2g40a1'.split()):
        need(re.fullmatch(key+rb'=-?\d+(?:,-?\d+)*;\xff*',cal[128*i:128*i+128]),'校准记录格式不匹配')
    need(re.fullmatch(rb'[0-9a-fA-F]{24}',pair) and pair[:12].lower()!=pair[12:].lower(),'设备地址格式异常')
    for addr in (pair[:12],pair[12:]):
        need(int(addr,16) and not int(addr[:2],16)&1,'设备地址无效')
    return {'calibration.bin':cal,'bt.pair':pair}
def payload(fw,board):
    return dict(firmware(fw),**check_board(file(board/'calibration.bin',True),file(board/'bt.pair',True)))
def put(folder,data):
    for name,blob in data.items():
        with (folder/name).open('xb') as f:
            os.fchmod(f.fileno(),0o600)
            f.write(blob)
def model():
    need(platform.machine()=='aarch64' and read(Path('/sys/class/dmi/id/product_name'))=='HUAWEIPGU-WBY0','仅支持 W510 PGU-WBY0 ARM64')
    need(read(BOARD/'firmware_node/path')==r'\_SB_.WIFI' and
         read(SPI/'firmware_node/path')==r'\_SB_.SPI0.COM2' and
         read(SPI/'firmware_node/hid')=='SC16IS750','ACPI 设备不匹配')
    rp=PCI.resolve(strict=True).parent
    need(rp.name=='0000:00:0c.0' and [read(rp/k) for k in ('vendor','device')]==['0x19e5','0xa120']
         and [read(PCI/k) for k in ('vendor','device','revision')]==['0x19e5','0x1103','0x02'],'PCI 拓扑或芯片版本不匹配')
def check_kernel(k,tree=None):
    need(re.fullmatch(r'(?:6\.(?:6|18)|7\.[0-4])\.[0-9][\w.+~-]*',k),'当前支持 6.6.x、6.18.x 和 7.0.x 至 7.4.x，其他系列需先验证接口')
    tree=tree or Path('/lib/modules')/k/'build'
    need(all((tree/f).is_file() for f in ('Makefile','Module.symvers','include/generated/autoconf.h')),'缺少匹配的内核开发包 '+k)
    config=read(tree/'include/generated/autoconf.h')
    for key in ('ARM64','ACPI','PCI','SPI','REGMAP_SPI','BT','CFG80211','SERIAL_DEV_BUS','SERIAL_CORE','MODULES'):
        need(re.search(r'^#define CONFIG_'+key+r'(?:_MODULE)? 1$',config,re.M),'内核缺少 '+key)
    return tree
def readonly(p):
    while not p.exists():p=p.parent
    return bool(os.statvfs(p).f_flag & os.ST_RDONLY)
def backend():
    return 'private' if any(readonly(Path(p)) for p in ('/usr/src','/var/lib/dkms','/lib/modules/'+K)) else 'system'
def mode():
    m=read(DEST/'mode')
    need(m in ('private','system'),'后端配置无效')
    return m
def dkms(action,k,m,root):
    args=['dkms',action,'-m',NAME,'-v',VERSION]
    if action=='remove': args+=['--all']
    else: args+=['-k',k]
    if m=='private':
        cache=root/'cache'
        for name in ('state','modules'): (cache/name).mkdir(exist_ok=True,parents=True)
        # DKMS 3 searches install_tree/K/build/scripts for the signing tool.
        location=cache/'modules'/k
        location.mkdir(exist_ok=True)
        tree=Path('/lib/modules')/k/'build'
        if not os.path.lexists(location/'build'):
            (location/'build').symlink_to(tree)
        need((location/'build').resolve()==tree.resolve(),'内核开发包链接异常')
        args+=['--sourcetree',root/'src','--dkmstree',cache/'state','--installtree',cache/'modules','--kernelsourcedir',Path('/lib/modules')/k/'build']
    if action in ('build','install'): args+=['-j','6']
    invoke(*args)
def private_tree(root): return root/'cache/state'/NAME/VERSION
def module_path(k,m,root):
    if m=='system':
        r=subprocess.run(['modinfo','-k',k,'-F','filename',MODULE],capture_output=True,text=True)
        if r.returncode: return None
        return Path(r.stdout.strip())
    paths=list((private_tree(root)/k).glob('*/module/'+MODULE+'.ko*'))
    need(len(paths)<=1,'模块副本不唯一')
    return paths[0] if paths else None
def verify_ko(ko,k):
    need(ko and ko.is_file(),'找不到已构建模块')
    def field(f):return output('modinfo','-F',f,ko)
    need(field('name')==MODULE and field('vermagic').split()[0]==k and not field('alias'),'模块名称、内核或自动加载别名异常')
    need(field('version')==VERSION and 'w510_bfg_wakes' in field('parm'),'驱动版本不符')
    return ko
def build(k,m,root,register=False):
    check_kernel(k)
    if register:dkms('add',k,m,root)
    if module_path(k,m,root) is None:
        dkms('build' if m=='private' else 'install',k,m,root)
    ko=verify_ko(module_path(k,m,root),k)
    print('已核验',k,m,ko.name,'srcversion',output('modinfo','-F','srcversion',ko),flush=True)
    return ko
def inputs(args,tree):
    data={}
    if args.board:
        data=check_board(file(args.board/'calibration.bin',True),file(args.board/'bt.pair',True))
    else:
        print('运行时由内核直接读取 I2C1 EEPROM，安装不采集主板数据。')
    if args.firmware:
        data.update(firmware(args.firmware))
    elif not args.check:
        data.update(runpy.run_path(str(BASE/'bootstrap.py'))['download']())
    return data

def install(args):
    model()
    tree=check_kernel(K)
    for tool in ('make','gcc','dkms','modinfo','modprobe','iw','ip','nmcli','bluetoothctl'):
        need(shutil.which(tool),'缺少命令 '+tool)
    m=backend() if args.mode=='auto' else args.mode
    print('机型和内核开发包通过。后端',m,flush=True)
    if args.check:
        inputs(args, tree)
        return
    need(os.geteuid()==0,'安装需要本机管理员权限')
    need(not LEGACY.exists() and not any(os.path.lexists(p) for p in ('/usr/local/lib/w510-combo','/usr/local/sbin/w510-combo','/etc/systemd/system/w510-combo.service')), '请先卸载旧版 w510-combo')
    need(not os.path.lexists(DEST) and not os.path.lexists(CMD),'已有安装，未覆盖')
    if m=='system':
        need(backend()=='system','系统目录只读，请使用 private')
        need(not os.path.lexists(SYS_SRC) and not (Path('/var/lib/dkms')/NAME).exists()
             and not module_path(K,m,DEST),'系统已有同名源码或模块')
    data=inputs(args,tree)
    print('安装输入已校验。',flush=True)
    DEST.parent.mkdir(exist_ok=True,parents=True)
    CMD.parent.mkdir(exist_ok=True,parents=True)
    with tempfile.TemporaryDirectory(dir=DEST.parent) as tmp:
        target=Path(tmp)/NAME
        target.mkdir(mode=0o700)
        for f in ['w510.py','autostart.sh','prepared.sha256','firmware.sha256','README.md','LICENSE']:
            shutil.copyfile(BASE/f,target/f)
        (target/'w510.py').chmod(0o700)
        shutil.copytree(BASE/'src'/SRC,target/'src'/SRC)
        (target/'private').mkdir(mode=0o700)
        put(target/'private',data)
        (target/'mode').write_text(m)
        if args.board:
            (target/'digest').write_text(hashof(data['calibration.bin']+data['bt.pair']))
        target.rename(DEST)
        try:
            if m=='system': SYS_SRC.symlink_to(DEST/'src'/SRC)
            build(K,m,DEST,True)
            CMD.symlink_to(DEST/'w510.py')
        except BaseException:
            if m=='system' and SYS_SRC.is_symlink() and SYS_SRC.resolve()==DEST/'src'/SRC:
                if (Path('/var/lib/dkms')/NAME/VERSION).exists(): dkms('remove',K,m,DEST)
                SYS_SRC.unlink()
            DEST.rename(target)
            raise
    print('驱动已安装，未加载。')
def uninstall():
    need(not MOD.exists(),'联合模块仍加载，停止。请在未加载的启动中卸载')
    need(CMD.is_symlink() and CMD.resolve()==DEST/'w510.py','管理入口不匹配')
    if os.path.lexists('/etc/systemd/system/w510-hi1103-wifi-bluetooth.service'):
        invoke('bash',DEST/'autostart.sh','disable')
    if mode()=='system':
        need(SYS_SRC.is_symlink() and SYS_SRC.resolve()==DEST/'src'/SRC,'源码链接不匹配')
        dkms('remove',K,'system',DEST)
        SYS_SRC.unlink()
    CMD.unlink()
    shutil.rmtree(DEST)
    print('已移除联合包及其私有副本，原始文件未改动。')

def phy_status():
    # Compare permanent identities only. NetworkManager may randomize the active MAC.
    try:
        dev=NET/station()
        phy=dev/'phy80211'
        addr=read(phy/'macaddress').lower()
        valid=(re.fullmatch(r'(?:[0-9a-f]{2}:){5}[0-9a-f]{2}',addr)
               and int(addr.replace(':',''),16) and not int(addr[:2],16)&1)
        state='有效' if valid else '异常'
        if valid and shutil.which('ethtool'):
            result=subprocess.run(['ethtool','-P',dev.name],capture_output=True,text=True,timeout=3)
            if result.returncode==0 and 'Permanent address:' in result.stdout:
                state='与接口永久地址一致' if result.stdout.strip().lower().endswith(addr) else '与接口永久地址不同'
        print(phy.resolve().name,dev.name,'PHY 地址',state)
    except (ValueError,OSError,subprocess.SubprocessError):
        print('无法核对 PHY 地址')

def status():
    print('内核',K,'管理方式',mode() if BASE==DEST else '解包目录')
    if OLD.exists() or LEGACY.exists(): print('检测到旧版或实验版 hi110x，保持原样')
    print(MODULE,'已加载' if MOD.exists() else '未加载')
    if MOD.exists():
        for p in [MOD/'version',BOOT/'plat',BOOT/'wifi',MOD/'parameters/w510_bfg_wakes',MOD/'parameters/w510_buart_stats']:
            if p.exists():print(p.name,read(p))
        phy_status()
    print('HCI',[x.name for x in Path('/sys/class/bluetooth').glob('hci[0-9]*')])

def free_board():
    need(not OLD.exists() and not LEGACY.exists() and not Path('/run/w510-combo').exists() and not MOD.exists() and not BOOT.exists() and not RUN.exists(),
         '已有驱动或本次启动已有操作记录，保持当前系统不变。不支持热切换')
    need(not any((p/'driver').exists() for p in (PCI,BOARD,SPI)) and read(PCI/'power_state')=='D0','PCI、ACPI 或 SPI 已占用或电源状态不符')
    need(not any(Path('/sys/class/ieee80211').glob('phy*')) and
         not any(Path('/sys/class/bluetooth').glob('hci[0-9]*')),'已有其他无线设备，停止以避免误操作')
    need(output('findmnt','-n','-o','FSTYPE','-T','/run')=='tmpfs','需要 /run tmpfs')
    need(read(Path('/proc/sys/kernel/modules_disabled'))=='0','系统已禁用模块加载')
def write_once(p,value):
    data=(value+'\n').encode()
    print('初始化',p.name,value,flush=True)
    with p.open('wb',buffering=0) as f:
        need(f.write(data)==len(data),'写入不完整，勿重试')
def station():
    found=[]
    for block in re.split(r'(?m)^\s*Interface ',output('iw','dev'))[1:]:
        lines=block.splitlines()
        if lines and any(l.strip()=='type managed' for l in lines[1:]):
            found.append(lines[0].strip())
    need(len(found)==1 and (NET/found[0]/'phy80211').exists(),'需要唯一的 Wi-Fi 客户端')
    return found[0]
def nm(iface,field):
    return output('nmcli','-g','GENERAL.'+field,'device','show',iface).split()[0]
def idle(iface):
    p=NET/iface
    return (station()==iface and nm(iface,'STATE')=='30' and int(read(p/'flags'),16)&1 and
            (read(p/'carrier')=='0' or read(p/'operstate')=='dormant') and
            output('iw','dev',iface,'link')=='Not connected.')
def enable_bt(iface,pair):
    # Only the new station from this invocation may be temporarily disconnected.
    for _ in range(20):
        try:
            if nm(iface,'STATE') not in ('10','20'):break
        except subprocess.CalledProcessError:pass
        time.sleep(0.5)
    restore=nm(iface,'AUTOCONNECT')=='yes'
    try:
        if restore:invoke('nmcli','device','set',iface,'autoconnect','no')
        if nm(iface,'STATE') in ('40','50','60','70','80','90','100'):
            invoke('nmcli','-w','10','device','disconnect',iface)
        for _ in range(20):
            if idle(iface):break
            time.sleep(0.5)
        else:raise ValueError('WLAN 未稳定进入已开启且未关联状态')
        control=MOD/'parameters/w510_bt_step'
        write_once(control,'bridge')
        need((SPI/'driver').resolve().name=='w510-buart','SPI 桥未注册')
        ports=[p for p in (Path('/sys/class/tty/ttyWSC0'),Path('/sys/class/tty/ttySC0'))
               if p.exists() and SPI.resolve() in p.resolve().parents]
        need(len(ports)==1 and read(PS/'baud_rate')=='4000000' and read(PS/'flow_cntrl')=='1',
             '串口、4 Mbaud 或流控不符')
        need(idle(iface) and not any(Path('/sys/class/bluetooth').glob('hci[0-9]*')),'无线状态发生变化')
        write_once(control,'hci')
        for _ in range(15):
            time.sleep(1)
            result=subprocess.run(['bluetoothctl','list'],capture_output=True,text=True,timeout=6)
            addresses=re.findall(r'(?im)^Controller\s+([0-9a-f:]{17})\s',result.stdout)
            stats=dict(s.split('=') for s in read(MOD/'parameters/w510_buart_stats').split())
            if (len(addresses)==1 and addresses[0] not in ('00:00:00:00:00:00','FF:FF:FF:FF:FF:FF')
                    and (pair is None or addresses[0].replace(':','').lower()==pair[12:].decode().lower())
                    and all(int(stats[x])>0 for x in ('opens','tx_queued','rx_seen'))):
                print('BlueZ 已识别本机控制器，串口有收发')
                return
        raise ValueError('未确认 BlueZ 初始化完成，请查看日志。不要强制卸载')
    finally:
        if restore:invoke('nmcli','device','set',iface,'autoconnect','yes')
def controller(ko):
    ctl=Path('/sys/devices/platform/HISI02A2:01')
    need(read(ctl/'firmware_node/path')==r'\_SB_.I2C1' and
         read(ctl/'firmware_node/hid')=='HISI02A2','控制器 ACPI 身份异常')
    if not (ctl/'driver').exists():
        plat=ko.parent/'w510_dw_platform.ko'
        core=ko.parent/'w510_dw_core.ko'
        if plat.is_file():
            for driver in ([core,plat] if core.exists() else [plat]):
                need(output('modinfo','-F','name',driver)==driver.stem and
                     output('modinfo','-F','vermagic',driver).split()[0]==K and
                     not output('modinfo','-F','alias',driver),'I²C 模块与目标不符')
                need(not (Path('/sys/module')/driver.stem).exists(),'已有同名辅助模块')
                if K.startswith('6.6.'):
                    invoke('modprobe','i2c_designware_core')
                invoke('insmod',driver)
        else:
            invoke('modprobe','i2c_designware_platform')
    need((ctl/'driver').resolve(strict=True).name=='i2c_designware','I2C1 驱动不匹配')
    devs=[d for d in ctl.glob('i2c-*') if re.fullmatch('i2c-[0-9]+',d.name)]
    need(len(devs)==1,'I2C1 适配器不唯一')
    dev=devs[0]
    bus=Path('/sys/bus/i2c/devices')
    need((bus/dev.name).resolve(strict=True)==dev and
         not os.path.lexists(bus/(dev.name[4:]+'-0054')),'I2C1 映射改变或 0x54 已被占用')
    print('I2C1 就绪',dev.name,flush=True)

def start(wifi_only=False):
    model()
    free_board()
    m=mode()
    data=firmware(DEST/'private')
    if (DEST/'digest').exists():
        data=payload(DEST/'private',DEST/'private')
        need(hashof(data['calibration.bin']+data['bt.pair'])==read(DEST/'digest'),'校准副本已变化')
    ko=module_path(K,m,DEST)
    if ko is None:ko=build(K,m,DEST)
    snapshot='bt.pair' in data
    if not wifi_only:
        need(output('nmcli','-t','-f','RUNNING','general')=='running','需要 NetworkManager')
    verify_ko(ko,K)
    for check,ok in [('/sys/kernel/security/lockdown','[none]'),('/sys/module/module/parameters/sig_enforce','N')]:
        if Path(check).exists() and ok not in read(Path(check)):
            need(output('modinfo','-F','signer',ko),'需要使用本机受信任的密钥签名')
    free_board()
    RUN.mkdir(mode=0o700)
    put(RUN,data)
    for dep in output('modinfo','-F','depends',ko).split(','):
        if dep:invoke('modprobe',dep)
    if not snapshot:controller(ko)
    invoke('insmod',ko,'w510_enable=1','w510_snapshot='+str(int(snapshot)),'autoboot=0','ssi_dump=0')
    need(read(MOD/'version')==VERSION and read(MOD/'parameters/autoboot')=='N','加载模块不匹配')
    for name in ('plat','wifi'):
        p=BOOT/name
        need(read(p)=='uninit','已有初始化状态')
        write_once(p,'init')
        need(read(p)=='running',name+' 未就绪')
    iface=station()
    print('Wi-Fi 客户端',iface)
    if not wifi_only:enable_bt(iface,data.get('bt.pair'))
    status()

def main():
    os.umask(0o077)
    cli=argparse.ArgumentParser()
    commands=cli.add_subparsers(dest='action',required=True)
    i=commands.add_parser('install',allow_abbrev=False)
    i.add_argument('--mode',choices=('private',),default='private')
    i.add_argument('--firmware',type=Path,help='本地固件目录，默认从 GitHub 下载并校验')
    i.add_argument('--board',type=Path,help='本机备份目录，默认在模块加载时由内核读取 EEPROM')
    i.add_argument('--check',action='store_true')
    commands.add_parser('build').add_argument('kernel',nargs='?',default=K)
    for name in ('start','wifi','status','uninstall','logs'): commands.add_parser(name)
    a=cli.parse_args()
    if a.action=='status':return status()
    if a.action=='install':
        if a.check or os.geteuid()!=0: return install(a)
        with open('/run/w510-hi1103-wifi-bluetooth-install.lock','a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            return install(a)
    need(BASE==DEST and os.geteuid()==0,'请使用已安装的管理命令和 sudo')
    if a.action=='build':build(a.kernel,mode(),DEST)
    elif a.action=='uninstall':uninstall()
    elif a.action=='logs':
        for line in output('dmesg','--color=never').splitlines():
            if re.search('hi110|w510|bfgx|buart|hci[0-9]|sc16is|serdev|04:00.0',line,re.I):
                print(re.sub(r'(?i)(?:[0-9a-f]{2}:){5}[0-9a-f]{2}|\b[0-9a-f]{12}\b','[redacted]',line))
    else:start(a.action=='wifi')
if __name__=='__main__':
    try: main()
    except (ValueError,KeyError,OSError,subprocess.SubprocessError) as e:
        sys.exit('停止：'+str(e))
