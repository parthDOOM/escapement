"""Do the two Ethernet sending lines have their pull-downs? The chip drives TD+ (uio[0]) and TD- (uio[1]) high for 1 ms, lets go, and reads
both pins 32 times 1 us apart and 32 times 100 us apart. A line with its pull-down reads 0 at once and stays 0. python diag/tdpull.py"""
import json, subprocess, sys
sys.path.insert(0, "<repo>/sw")
from escasm import assemble
src = """.entry 0, m
.own 0, 0
.own 1, 0
m:  ADDT 400
    EMIT 3, 3, 3
    MOVI r1, 40000
    ADDTR r1
    EMIT 3, 0, 0
    WAITT
    MOVI r0, 0
    LDLC 32
a:  ADDT 40
    WAITT
    GETP r2
    STT r2, r0, 0
    ADDI r0, 1
    DJNZ a
    LDLC 32
b:  ADDT 4000
    WAITT
    GETP r2
    STT r2, r0, 0
    ADDI r0, 1
    DJNZ b
    HALT
"""
im = assemble(src); words = [int(w) for w in im.words][:64]
code = f"""import barepico, bringup, time
io=barepico.open_io(sys_hz=160000000); b=bringup.Bringup(io,'bundles',out=lambda *a:None); io.select(); assert io.set_clock(40000000)==40000000
io.reset(True); time.sleep_ms(5); io.reset(False); time.sleep_ms(5); b.connect(); h=b.host
b.load({words}, [1,0,3,0,0,0,0], [0]*256)
for k in range(3):
    h.start(); time.sleep_ms(30); h.stop(); t=h.read_tape(0,64)
    for n,p in (('TD+ (J6 top col 6)',0),('TD- (J6 top col 5)',1)):
        s=''.join(str(x>>p&1) for x in t); print(n,'1 us:',s[:32],' 100 us:',s[32:])
print('fault', h.status()['fault'])
"""
print(subprocess.run(["mpremote", "connect", "COM8", "exec", code], capture_output=True, text=True, timeout=60).stdout)
