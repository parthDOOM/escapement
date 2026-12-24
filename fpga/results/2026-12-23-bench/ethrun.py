"""One Ethernet bench run, logged: python ethrun.py tx|rx|edges|ping|trxb NAME [ethbench options]
The laptop's port counters are read before and after, and go into the log with the chip's console."""
import json, re, subprocess, sys, threading, time
from pathlib import Path
HERE = Path(__file__).resolve().parent
PS1 = HERE.parents[1] / "wt-fixes/fpga/tangprimer25k/bench.ps1"
kind, name, opts = sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else ""
NOW = lambda: time.strftime("%Y-%m-%d %H:%M:%S")
KEYS = ("ReceivedBroadcastPackets", "ReceivedUnicastPackets", "ReceivedPacketErrors", "SentBroadcastPackets", "SentMulticastPackets", "SentUnicastPackets")
def port():
    q = "$a=Get-NetAdapter Ethernet; $s=Get-NetAdapterStatistics Ethernet; @{Status=$a.Status; LinkSpeed=$a.LinkSpeed; " + "; ".join(f"{k}=[string]$s.{k}" for k in KEYS) + "} | ConvertTo-Json -Compress"
    return json.loads(subprocess.run(["powershell.exe", "-NoProfile", "-Command", q], capture_output=True, text=True).stdout)
n = 1
while (HERE / f"eth/{name}-{n}.log").exists():
    n += 1
log = (HERE / f"eth/{name}-{n}.log").open("w", encoding="utf-8", newline="\n")
def say(t):
    print(t[:200], flush=True); log.write(t + "\n"); log.flush()
a = port(); say(f"start {NOW()}  {kind} {opts}"); say(f"laptop before: {json.dumps(a)}")
cmd = {"tx": "eth", "rx": "ethrx", "edges": "ethedges", "ping": "ethping"}[kind]
p = subprocess.Popen(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(PS1), cmd, "-Port", "COM8"] + (["-Opts", opts] if opts else []),
                     stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
threading.Timer(240, lambda: subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True)).start() if False else None
for line in p.stdout:
    say(line.rstrip())
rc = p.wait(); time.sleep(1); b = port()
say(f"laptop after:  {json.dumps(b)}")
d = {k: int(b[k]) - int(a[k]) for k in KEYS}
say(f"laptop change: {json.dumps(d)}"); say(f"end {NOW()} rc={rc} -> eth/{name}-{n}.log")
