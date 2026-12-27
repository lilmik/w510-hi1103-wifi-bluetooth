"""Install the private manual-start W510 bundle without touching running modules."""
import hashlib,os,stat,sys,tempfile,subprocess,shutil,platform
from pathlib import Path
base=Path(__file__).resolve().parent
prefix=Path('/usr/local')
def ensure(ok,msg):
    if not ok: raise ValueError(msg)
def copy_checked(src,dst,digest):
    ensure(stat.S_ISREG(src.lstat().st_mode),str(src)+' 不是普通文件')
    data=src.read_bytes()
    ensure(hashlib.sha256(data).hexdigest()==digest,'校验失败 '+src.name)
    dst.parent.mkdir(parents=True,exist_ok=True)
    with dst.open('xb') as f: f.write(data)
def install(prefix,cal):
    target=prefix/'lib/w510-hi1103'
    cmd=prefix/'sbin/w510-wifi'
    ensure(not os.path.lexists(target) and not os.path.lexists(cmd),'目标已存在，未覆盖。')
    ensure(stat.S_ISREG(cal.lstat().st_mode) and cal.stat().st_size==1548 and not cal.stat().st_mode&0o077,'校准副本长度或权限异常')
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        staged=Path(tmp)/'driver'
        staged.mkdir(mode=0o700)
        manifest=(base/'SHA256SUMS').read_text()
        for line in manifest.splitlines():
            digest,rel=line.split(maxsplit=1)
            ensure(not Path(rel).is_absolute() and '..' not in Path(rel).parts,'路径无效')
            copy_checked(base/rel,staged/rel,digest)
        (staged/'SHA256SUMS').write_text(manifest)
        copy_checked(cal,staged/'calibration.bin',(staged/'local-cal.sha256').read_text().strip())
        (staged/'manage').chmod(0o700)
        (staged/'.w510-private-023').touch()
        subprocess.run(['/usr/bin/python3','-I',str(staged/'test.py'),'verify'],check=True)
        staged.rename(target)
        try: os.link(target/'manage',cmd)
        except OSError:
            target.rename(staged)
            raise
    print('安装完成，未加载驱动或设置开机启动。',cmd)
if __name__=='__main__':
    os.umask(0o077)
    os.environ['PATH']='/usr/sbin:/usr/bin:/sbin:/bin'
    try:
        ensure(os.geteuid()==0,'请用 sudo 运行安装程序')
        ensure(platform.release()=='6.18.48-arm64-desktop-rolling' and platform.machine()=='aarch64','首次安装仅适配本机已验证内核')
        ensure((Path('/sys/class/dmi/id/product_name').read_text().strip()=='HUAWEIPGU-WBY0') and 'ID=deepin' in Path('/etc/os-release').read_text(),'机型或系统不符')
        ensure(shutil.which('dkms') and shutil.which('iw'),'缺少 dkms 或 iw')
        ensure(len(sys.argv)==2,'请指定本机 calibration.bin')
        install(prefix,Path(sys.argv[1]))
    except (ValueError,OSError,subprocess.CalledProcessError) as e: sys.exit(f'安装停止：{e}')
