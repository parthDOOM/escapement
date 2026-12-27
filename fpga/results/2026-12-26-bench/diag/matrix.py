"""The chip pulls uio[2], [3], [6], [7] low one at a time (the others released); the Pico reads the four rows. python diag/matrix.py"""
import subprocess, sys
sys.path.insert(0, "<repo>/sw")
from escasm import assemble
PINS = tuple(int(x) for x in sys.argv[1:]) or (2, 3, 6, 7)
progs = {}
for pin in PINS:
    im = assemble(f".entry 0, m\n.own {pin}, 0\nm: ADDT 100\n EMIT {1 << pin}, 0, {1 << pin}\n WAITT\ne: JMP e\n")
    progs[pin] = [int(w) for w in im.words][:16]
code = f"""import barepico, bringup, time
from machine import Pin
io=barepico.open_io(sys_hz=125000000); b=bringup.Bringup(io,'bundles',out=lambda *a:None); io.select(); io.set_clock(25000000)
io.reset(True); time.sleep_ms(5); io.reset(False); time.sleep_ms(5); b.connect(); h=b.host
rows=((9,'GP9 uio0'),(18,'GP18 uio1'),(19,'GP19 uio2'),(20,'GP20 uio3'),(26,'GP26 uio6'),(27,'GP27 uio7'))
for g,_ in rows: Pin(g,Pin.IN,None)
print('released:', [(n,Pin(g).value()) for g,n in rows])
for pin,w in {progs}.items():
    b.load(w,[1,0,1<<pin,0,0,0,0],[0]*256); h.start(); time.sleep_ms(3)
    print('chip pulls uio[%d] low -> low rows:'%pin, [n for g,n in rows if not Pin(g).value()], 'fault', h.status()['fault']); h.stop()
"""
print(subprocess.run(["mpremote", "connect", "COM8", "exec", code], capture_output=True, text=True, timeout=40).stdout)
