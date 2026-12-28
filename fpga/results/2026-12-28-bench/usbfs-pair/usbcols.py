"""The chip drives one of J6's eight pins high, the others low, in turn; which Pico pins follow? (GP9 = wire 22 = the 1.5 kohm, GP18 = 23, GP19 = 24)"""
import subprocess, sys; sys.path.insert(0, "<repo>/sw")
from escasm import assemble
own = "".join(f".own {p}, 0\n" for p in range(8))
W = [[int(w) for w in assemble(f".entry 0, m\n{own}m: ADDT 400\n EMIT 255, {1 << v}, 255\nl: JMP l\n").words][:16] for v in range(8)]
COL = ["top 6", "top 5", "top 4", "top 3", "bottom 6", "bottom 5", "bottom 4", "bottom 3"]
code = f"""import barepico, bringup, time
from machine import Pin
io=barepico.open_io(sys_hz=125000000); b=bringup.Bringup(io,'bundles',out=lambda *a:None); io.select(); io.set_clock(25000000)
G=(9,18,19,20,21,22,26,27); R=[]
io.reset(True); time.sleep_ms(5); io.reset(False); time.sleep_ms(5); b.connect(); h=b.host; W={W}
b.load(W[0]+[0]*48, [1,0,255,0,0,0,0], [0]*256)
for w in W:
    h.write_imem(0, w); h.start(); time.sleep_ms(10)
    R.append([sum(Pin(g,Pin.IN).value() for _ in range(200)) for g in G]); h.stop()
for i,g in enumerate(G): print(g, [r[i] for r in R])
io.reset(True)"""
out = subprocess.run(["mpremote", "connect", "COM8", "exec", code], capture_output=True, text=True, timeout=30).stdout
for l in out.splitlines():
    try: g, r = l.split(" ", 1); r = eval(r)
    except Exception: print(l); continue
    hit = [COL[i] for i, x in enumerate(r) if x > 190]; print(f"GP{g:3s} follows", hit if len(hit) == 1 and min(r) < 5 else f"nothing {r}")
