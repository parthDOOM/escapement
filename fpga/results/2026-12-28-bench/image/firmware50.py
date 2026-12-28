"""firmware50.py N NAME: batch N (0 to 2) of the firmware step at 50 MHz instead of 25: every program's digest and certificate, on the image NAME now loaded.
Logs and proofs go to firmware50/NAME/."""
import sys, time
from pathlib import Path
import bench
n, name = int(sys.argv[1]), sys.argv[2]
out = Path(__file__).resolve().parent / "firmware50" / name; out.mkdir(parents=True, exist_ok=True)
bench.EVIDENCE = out
own = bench.stage
bench.stage = lambda call, log: own("[setattr(m, 'F_CLK', 50000000) for m in (barepico, bringup)]; " + call.replace("sys_hz=125000000", "sys_hz=100000000"), log)
sys.exit(0 if bench.run_batch(n, f"/esc_bench50_{int(time.time())}") else 1)
