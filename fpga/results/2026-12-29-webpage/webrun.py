"""The page bench from the laptop (RUNLOG.md).
    python webrun.py build                 the bundles, their certificates and the Pico's modules
    python webrun.py pico                  the same, copied to the Pico into /web and compared by SHA-256
    python webrun.py look                  the cable, its address, administrator rights, the Pico: what is ready and what is not
    python webrun.py plain|two|one [SEED] [--no-browser]     one page, captured and judged (as administrator, for the capture)
plain: one copy and no stops. two: the driving copy stopped inside every frame. one: to compare, one copy stopped inside each frame of the page."""
import ctypes, hashlib, json, os, re, subprocess, sys, tempfile, threading, time
from pathlib import Path
H = Path(__file__).resolve().parent; R = H.parents[2]; B = H / "build"; ADAPTER = os.environ.get("ESC_ETH", "Ethernet"); URL = "http://169.254.0.42/"
MODULES = [R / "sw/eschost/protocol.py", R / "sw/rp2350/bringup.py", R / "fpga/tangprimer25k/barepico.py", R / "fpga/tangprimer25k/ethbench.py", R / "fpga/results/2026-12-28-bench/eth/ethpair.py", H / "webtcp.py", H / "ethweb.py", H / "pingshot.py"]
KEYS = ("ReceivedUnicastPackets", "ReceivedBroadcastPackets", "ReceivedPacketErrors", "ReceivedDiscardedPackets", "SentUnicastPackets")
sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()


def build():
    sys.path.insert(0, str(R / "sw"))
    from escasm import assemble_file, understudy
    from escert import certify
    for d in ("mpy", "bundles"): (B / d).mkdir(parents=True, exist_ok=True)
    a = assemble_file(R / "fpga/tangprimer25k/eth_trx.asm"); ok = True
    for name, i in (("eth_trx", a), ("eth_trx_pair", understudy(a))):
        cfg = [i.ctx_enable_mask, i.entry_pcs_packed, i.pin_owned_mask, i.pin_owner_packed, i.pin_od_mask, i.ctx_bank_mask, i.ctx_pair_mask, i.ctx_page_packed, i.ctx_span_mask, i.ctx_under_mask]
        (B / f"bundles/{name}.json").write_text(json.dumps({"name": name, "words": i.words[:max(k for k, w in enumerate(i.words) if w) + 1], "tape": {str(t): i.tape[t] for t in i.tape_used}, "cfg": cfg}))
        c = [str(x)[:60] for x in certify(i)]; ok &= all("CHECKED" in x for x in c); print(name, c)
    for m in MODULES:
        ok &= subprocess.run([sys.executable, "-m", "mpy_cross", "-march=armv6m", "-o", str(B / f"mpy/{m.stem}.mpy"), "-s", m.name, str(m)]).returncode == 0
    print("built" if ok else "FAILED"); return ok


def picos():
    from serial.tools import list_ports
    return [x.device for x in list_ports.comports() if x.vid == 0x2E8A and x.pid == 5]


def port():
    p = picos()
    if len(p) != 1: raise SystemExit(f"one MicroPython Pico is needed, found {p or 'none'}")
    return p[0]


def pico():
    if not build(): return False
    p = port(); mp = lambda *a: subprocess.run(["mpremote", "connect", p, *a], stdin=subprocess.DEVNULL, capture_output=True, text=True)
    mp("exec", "import os\nfor d in ('web','web/bundles'):\n try: os.mkdir(d)\n except OSError: pass")
    files = {f"web/{f.name}": f for f in (B / "mpy").glob("*.mpy")} | {f"web/bundles/{f.name}": f for f in (B / "bundles").glob("*.json")}
    for r, f in files.items():
        x = mp("fs", "--no-verbose", "cp", str(f), ":" + r)
        if x.returncode: print(x.stderr[-300:]); return False
    got = mp("exec", "import os,hashlib,binascii\nfor d in ('web','web/bundles'):\n for n in os.listdir(d):\n  p=d+'/'+n\n  if os.stat(p)[0]&0x4000: continue\n  h=hashlib.sha256(); f=open(p,'rb')\n  while 1:\n   b=f.read(512)\n   if not b: break\n   h.update(b)\n  print(p,binascii.hexlify(h.digest()).decode())").stdout
    have = dict(x.split() for x in got.splitlines() if x.startswith("web/")); bad = [r for r, f in files.items() if have.get(r) != sha(f)]
    print(f"{len(files)} files on the Pico, {len(bad)} wrong {bad or ''}"); return not bad


def net():
    q = (f"$a=Get-NetAdapter '{ADAPTER}' -EA SilentlyContinue; $s=Get-NetAdapterStatistics '{ADAPTER}' -EA SilentlyContinue; $i=Get-NetIPAddress -InterfaceAlias '{ADAPTER}' -AddressFamily IPv4 -EA SilentlyContinue | "
         "Select -First 1; @{Status=[string]$a.Status; Speed=[string]$a.LinkSpeed; IP=[string]$i.IPAddress; State=[string]$i.AddressState; " + "; ".join(f"{k}=[string]$s.{k}" for k in KEYS) + "} | ConvertTo-Json -Compress")
    return json.loads(subprocess.run(["powershell.exe", "-NoProfile", "-Command", q], capture_output=True, text=True).stdout)


admin = lambda: bool(ctypes.windll.shell32.IsUserAnAdmin())
def browser():
    for p in (r"C:\Program Files\Google\Chrome\Application\chrome.exe", r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe", r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"):
        if Path(p).exists(): return p


def look():
    n = net(); p = picos()
    for ok, t in ((admin(), "administrator rights (for the capture)"), (len(p) == 1, f"the Pico: {p or 'not found'}"), (bool(n["Status"]), f"network port '{ADAPTER}': {n['Status'] or 'not found'} {n['Speed']} (Disconnected is right while the chip does not run)"),
                  (browser() is not None, f"browser: {browser()}"), ((B / "mpy/ethweb.mpy").exists(), "the Pico's modules are built")):
        print("  ok    " if ok else "  MISSING ", t)


def pk(*a):
    return subprocess.run(["pktmon", *a], capture_output=True, text=True, errors="replace")


def one(mode, seed, show):
    import webcheck
    if not admin(): raise SystemExit("the capture needs an administrator: open PowerShell with 'Run as administrator' and give the same command")
    D = H / "runs"; D.mkdir(exist_ok=True); k = 1
    while (D / f"{mode}-{k}.log").exists(): k += 1
    base = D / f"{mode}-{k}"; log = open(f"{base}.log", "w", encoding="utf-8", newline="\n"); t0 = time.time(); p = port()
    def say(t): log.write(t + "\n"); log.flush(); print(f"{time.time() - t0:4.0f}s", t[:180], flush=True)
    say(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {mode} seed={seed}"); before = net(); say("before " + json.dumps(before))
    pk("stop"); pk("filter", "remove"); pk("filter", "add", "EscapementWeb", "-m", "02-00-00-00-00-01")
    s = pk("start", "--capture", "--comp", "nics", "--pkt-size", "0", "-f", f"{base}.etl")
    if s.returncode: raise SystemExit("pktmon did not start: " + (s.stdout + s.stderr)[-300:])
    opts = {"plain": "stops=False", "two": "", "one": "single=True"}[mode]
    q = subprocess.Popen(["mpremote", "connect", p, "exec", f"import sys, gc; sys.path.insert(0, '/web'); import bringup; gc.collect(); import ethweb; gc.collect(); ethweb.serve(150, seed={seed}, bundles='/web/bundles', {opts})"],
                         stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
    ready = threading.Event(); win = []
    def go():
        ready.wait(60); end = time.time() + 60; n = {}
        while time.time() < end:                          # Windows gives itself a 169.254 address some seconds after the link is up
            n = net()
            if n["Status"] == "Up" and n["IP"].startswith("169.254.") and n["State"] == "Preferred": break
            time.sleep(1)
        else: say("laptop: no link or no 169.254 address after 60 s: " + json.dumps(n)); return
        say(f"laptop: link {n['Speed']}, address up")
        if show and browser(): say("laptop: opening the page"); win.append(subprocess.Popen([browser(), f"--app={URL}", "--window-size=1000,1300", "--no-first-run", "--no-default-browser-check", "--user-data-dir=" + tempfile.mkdtemp(prefix="escweb")], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        else: say("laptop: open " + URL)
    threading.Thread(target=go, daemon=True).start()
    try:
        for line in q.stdout:
            line = line.rstrip(); say(line)
            if line.startswith("ethweb: http"): ready.set()
        q.wait()
    finally:
        time.sleep(1); pk("stop"); pk("etl2pcap", f"{base}.etl", "-o", f"{base}.pcapng"); pk("filter", "remove"); after = net(); say("after  " + json.dumps(after))
        try: say("laptop change " + ", ".join(f"{x} {int(after[x]) - int(before[x])}" for x in KEYS))
        except ValueError: pass
    log.close(); lines = []
    ok = webcheck.judge(f"{base}.log", f"{base}.pcapng", lambda t: (lines.append(t), print(t)))
    (D / f"{mode}-{k}.verdict.txt").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n"); print(f"-> runs/{mode}-{k}.*"); return ok


if __name__ == "__main__":
    a = [x for x in sys.argv[1:] if not x.startswith("--")]; c = a[0] if a else ""
    if c in ("build", "pico"): sys.exit(not globals()[c]())
    if c == "look": look()
    elif c in ("plain", "two", "one"): sys.exit(not one(c, int(a[1]) if len(a) > 1 else 1, "--no-browser" not in sys.argv))
    else: print(__doc__)
