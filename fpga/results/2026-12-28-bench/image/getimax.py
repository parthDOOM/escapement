"""getimax.py MHZ...: the contract's I2C controller (its reply shows a GETI that does not clear) at each chip clock; six transactions each."""
import subprocess, sys
for m in sys.argv[1:]:
    c = f"""import gc, bringup; gc.collect()
import barepico, measuredprobe as p, machine
io=barepico.open_io(sys_hz=100000000); O=io.set_clock
io.set_clock=lambda hz: (machine.freq({int(m)*2}000000), O({int(m)}000000), hz)[2]
s=p.ProbeBench(io,'probe',out=lambda *a:None,f_chip=50000000); s.setup(); R=[]
for i in range(1):
    for case in ('late-data','stretch'):
        r=s.measured(case); R.append((r['reply'] if r['reply'] is None else hex(r['reply']), r['target']==[16474,1], r['fault']))
print(R); s.host.stop(); io.uio_pullups()"""
    subprocess.run(["mpremote", "connect", "COM8", "soft-reset"], capture_output=True, stdin=subprocess.DEVNULL)
    try: o = subprocess.run(["mpremote", "connect", "COM8", "exec", c], capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=60)
    except subprocess.TimeoutExpired: print(m, "MHz hung", flush=True); continue
    print(m, "MHz", (o.stdout + o.stderr).strip()[-500:], flush=True)
