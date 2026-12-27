"""Offline, unprivileged. No live hardware commands or network requests."""
import io, os, runpy, tempfile, contextlib
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch, Mock

assert os.geteuid() != 0
base = Path(__file__).resolve().parents[1]
helper = runpy.run_path(str(base/'bootstrap.py'))
g = helper['collect'].__globals__
lib = helper['lib']
driver = lib['inputs'].__globals__
def reject(fn, *args):
    try:
        fn(*args)
    except (ValueError, OSError):
        return
    raise AssertionError('unexpected success')

cal = b''.join((key + b'=1,-2,3;').ljust(128, b'\xff') for key in
               b'pa2ga0 pa5ga0 pa2gccka0 pa2gccka1 pa2ga1 pa5ga1 pa5glowa0 pa5glowa1 pa2g40a0 pa2g40a1'.split()).ljust(1536, b'\xff')
pair = b'020000000001020000000002'
raw = bytearray(b'\xff' * 32768)
raw[:1536] = cal
raw[4224:4236] = pair[:12]
raw[4352:4364] = pair[12:]
def collect(data):
    return helper['collect'](io.BytesIO(data+data[:512]).read)
for shift in (0,1,6,511,1535,4227,4356,32767):
    sample = collect(raw[shift:]+raw[:shift])
    assert sample == {'calibration.bin':cal+pair[:12], 'bt.pair':pair}
reject(collect,raw[:-1])
reject(collect,raw[:16384]*2)
reject(collect,bytes(32768))
reject(helper['collect'],io.BytesIO(raw+bytes(512)).read)
raw[4352:4364] = pair[:12]
reject(collect,raw)
reject(helper['unpack'],b'corrupt')
print('PASS EEPROM rotation, period, short read, ambiguous records, addresses, corrupt download')

with tempfile.TemporaryDirectory() as t:
    root=Path(t)
    ctl=root/'ctl'
    ctl.mkdir()
    (ctl/'driver').symlink_to(root/'i2c_designware')
    (root/'i2c_designware').mkdir()
    dev=ctl/'i2c-42'
    dev.mkdir()
    (root/dev.name).symlink_to(dev)
    with patch.dict(g, CTL=ctl, BUS=root, guard=Mock()):
        assert helper['adapter']()==(dev,42)
        (root/'42-0054').touch()
        reject(helper['adapter'])
        (ctl/'i2c-43').mkdir()
        reject(helper['adapter'])
    print('PASS dynamic adapter and occupied address guard')
    work=root/'work'
    work.mkdir()
    config=root/'include/generated'
    config.mkdir(parents=True)
    (config/'autoconf.h').touch()
    calls=[]
    def invoke(cmd,*args):
        if cmd=='insmod':
            calls.append(args[0].stem)
            if args[0].stem=='i2c-dev':
                raise OSError('simulated failure')
        if cmd=='rmmod':
            calls.append('-'+args[0])
    def output(cmd,flag,field,path):
        return path.stem.replace('-','_') if field=='name' else '6.18.48'
    with patch.dict(g, CTL=root/'absent', MODULES=root, guard=Mock(), CHAR=root/'char', SECURITY=()), patch.dict(lib,invoke=invoke,output=output):
        with contextlib.ExitStack() as stack:
            reject(helper['load_helpers'],root,'6.18.48',work,stack)
    assert calls==['i2c-designware-core','i2c-designware-platform','i2c-dev','-i2c_designware_platform','-i2c_designware_core']
    print('PASS reverse cleanup after partial temporary module load')
    args=SimpleNamespace(check=False,board=None,firmware=None,mode='private')
    dummy=dict(guard=Mock(),download=Mock(return_value={'fw':b'fw'}),capture=Mock(return_value=sample))
    with patch.object(runpy,'run_path',return_value=dummy):
        args.check=True
        lib['inputs'](args,root)
        assert not any(f.called for f in dummy.values())
        args.check=False
        assert lib['inputs'](args,root)==dict(sample,fw=b'fw')
        dummy['guard'].side_effect=ValueError()
        reject(lib['inputs'],args,root)
        assert dummy['capture'].call_count==dummy['download'].call_count==1
        args.board=root
        lib['put'](root,sample)
        assert lib['inputs'](args,root)==dict(sample,fw=b'fw')
        assert dummy['capture'].call_count==1
    print('PASS check-only, automatic install inputs, active module refusal, backup bypass')

# Emulate the file descriptor and the combined transfer boundary.
with patch.dict(g, adapter=lambda:(Path('/mock/i2c-42'),42)), \
     patch.object(Path,'exists',return_value=True), \
     patch.object(os,'open',return_value=99) as opened, \
     patch.object(os,'close') as closed, \
     patch.object(os,'fstat',return_value=SimpleNamespace(st_mode=0o020600,st_rdev=os.makedev(89,42))), \
     patch.object(g['fcntl'],'ioctl') as ioctl, \
     patch.object(os,'read') as rd:
    raw[4352:4364]=pair[12:]
    stream=io.BytesIO(raw+raw[:512])
    rd.side_effect=lambda fd,n:stream.read(n)
    assert helper['read_board']()==sample
    opened.assert_called_once_with(Path('/dev/i2c-42'),os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC)
    ioctl.assert_called_once_with(99,0x0703,0x54)
    assert rd.call_count==65 and all(c.args==(99,512) for c in rd.call_args_list)
    closed.assert_called_once_with(99)
print('PASS single unforced slave selection, read-only FD, 65 reads and close')
