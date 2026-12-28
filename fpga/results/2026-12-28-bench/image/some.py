"""some.py FOLDER MHZ OUT: the bundles in FOLDER alone through the firmware step at 25 or 50 MHz; logs and proof.json go to OUT/"""
import sys, time
from pathlib import Path
import bench
H = Path(__file__).resolve().parent; src, mhz, out = H / sys.argv[1], int(sys.argv[2]), H / sys.argv[3]; out.mkdir(parents=True, exist_ok=True); bench.EVIDENCE = out
r = f"/esc_some_{int(time.time())}"; files = {f":{r}/b/{p.name}": p for p in sorted(src.iterdir())}
bench.pico("exec", f"import os; os.mkdir({r!r}); os.mkdir({r + '/b'!r})", log="deploy.log")
try:
    bench.pico("fs", "--no-verbose", "cp", *files.values(), f":{r}/b/", log="deploy.log"); bench.hashes(files, "deploy.log")
    ok = bench.stage(f"[setattr(m, 'F_CLK', {mhz}000000) for m in (barepico, bringup)]; bringup.run(io=barepico.open_io(sys_hz={ {25: 125, 50: 100}[mhz]}000000), bundles={r + '/b'!r}, proof={r + '/proof.json'!r}, stages=[5], keep_going=True)", "bringup.log")
    bench.pico("fs", "cp", f":{r}/proof.json", out / "proof.json", log="deploy.log")
finally:
    bench.pico("exec", f"import os\nfor f in os.listdir({r + '/b'!r}):\n os.remove({r + '/b/'!r}+f)\nos.rmdir({r + '/b'!r})\nif 'proof.json' in os.listdir({r!r}): os.remove({r + '/proof.json'!r})\nos.rmdir({r!r})", log="deploy.log")
print((out / "bringup.log").read_text(encoding="utf-8")[-900:]); sys.exit(0 if ok else 1)
