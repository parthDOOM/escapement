"""python pingrun.py ping NAME [options of ethpair.tx / ethpair.ping]: one run of ethpair.py on the Pico, the laptop's counters before and after,
and for ping the laptop's own ping and UDP echo while it runs. Log: ping/NAME-n.log"""
import json, re, subprocess, sys, threading, time
from pathlib import Path
H = Path(__file__).resolve().parent; kind, name, opts = sys.argv[1], sys.argv[2], ", ".join(sys.argv[3:])
KEYS = ("ReceivedBroadcastPackets", "ReceivedUnicastPackets", "ReceivedPacketErrors", "ReceivedDiscardedPackets", "SentUnicastPackets")
n = 1
while (H / f"ping/{name}-{n}.log").exists(): n += 1
log = (H / f"ping/{name}-{n}.log").open("w", encoding="utf-8", newline="\n"); t0 = time.time()
def say(t): log.write(t + "\n"); log.flush(); print(f"{time.time() - t0:4.0f}s", t[:210], flush=True)
def port():
    q = "$a=Get-NetAdapter Ethernet; $s=Get-NetAdapterStatistics Ethernet; @{Status=$a.Status; " + "; ".join(f"{k}=[string]$s.{k}" for k in KEYS) + "} | ConvertTo-Json -Compress"
    return json.loads(subprocess.run(["powershell.exe", "-NoProfile", "-Command", q], capture_output=True, text=True).stdout)
say(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {kind} {opts}"); a = port(); say(f"before {a}")
call = f"ethpair.ping({opts})" if kind == "ping" else f"ethpair.tx({opts}{', ' if opts else ''}single={kind == 'single'})"
p = subprocess.Popen(["mpremote", "connect", "COM8", "exec", f"import gc, sys; sys.path.insert(0, '/web'); import bringup; gc.collect(); import pingshot; gc.collect(); pingshot.{call[8:]}"], stdin=subprocess.DEVNULL,
                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
def laptop():
    time.sleep(16); r = subprocess.run(["ping", "-n", "25", "-w", "1000", "169.254.0.42"], capture_output=True, text=True).stdout
    u = subprocess.run([sys.executable, str(H.parents[2] / "fpga/tangprimer25k/udpecho.py"), "25"], capture_output=True, text=True).stdout
    log.write("== ping\n" + r + "\n== udp\n" + u + "\n"); say("laptop: " + " ".join(x.strip() for x in r.splitlines() if "Received =" in x) + f"; UDP intact {len([x for x in u.splitlines() if 'bytes back' in x and 'NOT' not in x])} of 25")
th = threading.Thread(target=laptop)
if kind == "ping": th.start()
for line in p.stdout:
    if line.startswith("rx "): log.write(line)
    else: say(line.rstrip())
p.wait()
if kind == "ping": th.join()
time.sleep(1); b = port(); say(f"after  {b}"); say("laptop change " + ", ".join(f"{k} {int(b[k]) - int(a[k])}" for k in KEYS))
