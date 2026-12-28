"""The part of the bench that needs only the bring-up's 32 jumpers, start to end (about 35 minutes).

    python session.py                 every step in order; stops at a failed wiring check, else goes on
    python session.py old new         only these steps
    python session.py --list

Close every program that holds the Pico's serial port first. Each step writes log-<step>.txt here;
summary.txt has one line a step. A step can be run again on its own.
"""
import hashlib, json, os, re, subprocess, sys, threading, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE / "repo"
TP = REPO / "fpga" / "tangprimer25k"
STAGE = HERE / "stage"
FS = {"pinid": HERE / "build/pinid/pinid.fs", "new": HERE / "build/chip/chip.fs"}
OLD_SHA = "1d004ab3d8f48038d9c83f039437f7dde7359bb446638f64425882e21ce0e21f"
DISTRO, SUITE = "kali-linux", "/root/eda/oss-cad-suite"
CORE = ("bringup", "protocol", "barepico", "pinid", "latebench", "learnbench", "puzzlebench", "heldoutbench", "ethbench", "usbbench", "escapement_demo", "pairbench")
sys.dont_write_bytecode = True
env = {**os.environ, "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1", "ESC_WSL_DISTRO": DISTRO, "OSS_CAD_SUITE": SUITE}
PAIRS = ('ticks("pair_edges", 2000)', 'ticks("pair_line", 2000)', "uart(600)")
log = None


def say(t):
    print(t, flush=True)
    log.write(t + "\n"); log.flush()


def run(*cmd, timeout=1500, cwd=HERE, quiet=False):
    p = subprocess.Popen([str(c) for c in cmd], cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
    lines, late = [], threading.Event()

    def stop():                                    # also when the program prints nothing
        late.set()
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True)
    dog = threading.Timer(timeout, stop); dog.start()
    for line in p.stdout:
        lines.append(line.rstrip())
        log.write(line); log.flush()
        if not quiet:
            print("   ", line.rstrip()[:170], flush=True)
    rc = p.wait(); dog.cancel()
    if late.is_set():
        lines.append(f"TIMED OUT after {timeout} s"); log.write(lines[-1] + "\n"); log.flush()
        print("   ", lines[-1], flush=True)
        rc = rc or 1
    return rc, "\n".join(lines)


def wsl(cmd, **k):
    return run("wsl.exe", "-d", DISTRO, "--", "bash", "-c", cmd, **k)


def path_wsl(p):
    p = Path(p).resolve()
    return f"/mnt/{p.drive[0].lower()}{p.as_posix()[2:]}"


def pico():
    ports = [l.split()[0] for l in subprocess.run(["mpremote", "devs"], capture_output=True, text=True).stdout.splitlines() if "2e8a:0005" in l]
    if os.environ.get("ESC_PICO"):
        return os.environ["ESC_PICO"]
    if len(ports) != 1:
        raise SystemExit(f"MicroPython Picos found: {ports}. Plug in the Pico W alone, or set ESC_PICO=COMx")
    return ports[0]


def attach():
    """The Dock's debugger into WSL; usbipd needs a WSL session that stays open."""
    global keep
    keep = subprocess.Popen(["wsl.exe", "-d", DISTRO, "--", "sleep", "14400"], stdout=subprocess.DEVNULL)
    time.sleep(2)
    t = subprocess.run(["usbipd", "list"], capture_output=True, text=True).stdout.split("Persisted")[0]
    row = [l for l in t.splitlines() if "0403:6010" in l]
    if not row:
        raise SystemExit("the Dock's debugger (0403:6010) is not plugged in")
    if "Attached" not in row[0]:
        if "Not shared" in row[0]:
            raise SystemExit(f"in an administrator PowerShell, once: usbipd bind --busid {row[0].split()[0]}")
        run("usbipd", "attach", "--wsl", "--busid", row[0].split()[0], timeout=60)
        time.sleep(3)
    return True


ALIVE = """import barepico, time
from machine import Pin
io = barepico.open_io(sys_hz=125000000)
Pin(28, Pin.OUT).value(0); time.sleep_ms(20)
print('uo in reset', ''.join(str(Pin(g, Pin.IN).value()) for g in range(17, 9, -1)))"""


def load(which):
    """openFPGALoader can say DONE with the design not running (23 December, 19:51), so the chip's
    outputs in reset are read after each load: uo_out = 11111000. Up to three loads, each logged."""
    for k in range(3):
        if not load_once(which):
            return False
        if which == "pinid":
            return True
        out = mp("exec", ALIVE, quiet=True, timeout=30)[1]
        if "uo in reset 11111000" in out:
            say("the chip's outputs in reset: 11111000")
            return True
        say(f"load {k + 1}: the design is not running ({out.strip()[-60:]}); loading again")
    return False


def load_once(which):
    say(f"loading {FS[which].name}  sha256 {hashlib.sha256(FS[which].read_bytes()).hexdigest()}")
    r, out = wsl(f"source {SUITE}/environment; openFPGALoader -b tangprimer25k '{path_wsl(FS[which])}'", timeout=60, quiet=True)
    ok = r == 0 and re.search(r"DONE|CRC check\s*:\s*Success|100", out) is not None
    say("loaded" if ok else "LOAD FAILED:\n" + out[-600:])
    return ok


def mp(*a, **k):
    return run("mpremote", "connect", PORT, *a, **k)


def put(files):
    """{remote: local} onto the Pico, checked by SHA-256 there"""
    for r, l in files.items():
        if mp("fs", "--no-verbose", "cp", l, ":" + r, quiet=True)[0]:
            return False
    out = mp("fs", "sha256sum", *(":" + r for r in files), quiet=True)[1]
    got = dict(re.findall(r"^sha256sum :(\S+)\s*\n([0-9a-f]{64})", out, re.M))
    bad = [r for r, l in files.items() if got.get(r) != hashlib.sha256(Path(l).read_bytes()).hexdigest()]
    say(f"{len(files)} files on the Pico, {len(bad)} wrong {bad}")
    return not bad


def s_core():
    mp("exec", "import os; print(sorted(os.listdir('/'))); print(os.statvfs('/')[3])")
    mp("exec", "import os\nfor d in ('bundles',):\n try:\n  os.mkdir(d)\n except OSError:\n  pass", quiet=True)
    return put({**{f"{n}.py": STAGE / f"{n}.py" for n in CORE}, "sump.py": REPO / "sw/rp2350/sump.py", "olsstart.py": TP / "results/2026-11-28-sump/olsstart.py",
                "bundles/logic_analyzer.json": STAGE / "bundles/logic_analyzer.json", "bundles/logic_analyzer_stream.json": STAGE / "bundles/logic_analyzer_stream.json"})


def s_wiring():
    return load("pinid") and "WIRING: PASS" in mp("exec", "import pinid; pinid.run()", timeout=30)[1]


def s_old():
    if hashlib.sha256(FS["old"].read_bytes()).hexdigest() != OLD_SHA:
        raise SystemExit("chip-3.4.1.fs is not the release bitstream")
    return load("old") and run(sys.executable, "fixes_bench.py", "--port", PORT, "--expect", "old", "--out", "fixes-3.4.1.json")[0] == 0


def s_new():
    return load("new") and run(sys.executable, "fixes_bench.py", "--port", PORT, "--expect", "new", "--out", "fixes-v4.json")[0] == 0


def s_chip():
    return load("new")


def s_bringup():
    return load("new") and run(sys.executable, "bench.py", "bringup")[0] == 0


def s_firmware():
    return run(sys.executable, "bench.py", "firmware", timeout=2400)[0] == 0


def s_pairs():
    """Takeovers, judged tick by tick by the Pico; then a UART that never pauses while its two copies are replaced (about 25 minutes)."""
    files = {f"bundles/{n}.json": STAGE / f"pairs/{n}.json" for n in ("pair_edges", "pair_line", "pair_uart")}
    # (compiled here by build_mpy.sh with MicroPython 1.24.1's compiler: beside a 64 KB recording the sources do not fit the Pico)
    mp("exec", "import os\ntry:\n os.mkdir('pb')\nexcept OSError:\n pass", quiet=True)
    if not put({**{f"pb/{p.name}": p for p in sorted((HERE / "mpy").glob("*.mpy"))}, **files}):
        return False
    ok = True
    for what in PAIRS:
        mp("soft-reset", quiet=True)
        rc, out = mp("exec", f"import sys; sys.path.insert(0, '/pb'); import pairbench; pairbench.{what}", timeout=2400)
        rows = [json.loads(l) for l in out.splitlines() if l.startswith("{")]
        (HERE / "pairs.jsonl").open("a", encoding="utf-8", newline="\n").write("".join(json.dumps({"run": what, **r}) + "\n" for r in rows))
        ok &= rc == 0 and any(r.get("PASS") for r in rows)
    return ok


def s_refusal():
    return run(sys.executable, "bench.py", "refusal")[0] == 0


def s_judge():
    return run(sys.executable, "judge.py")[0] == 0


def ps(*a):
    return run("powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", TP / "bench.ps1", *a, "-Port", PORT)[0] == 0


def s_learn():
    return ps("learn")


def s_puzzle():
    ok = ps("puzzle")
    mp("exec", "import os\nfor f in os.listdir('puzzle'):\n os.remove('puzzle/'+f)\nos.rmdir('puzzle')", quiet=True)
    return ok


def s_loadchecked():
    return run(sys.executable, "loadchecked_bench.py", "--port", PORT)[0] == 0


def s_sump():
    """PulseView's driver captures two square waves through the chip (last run on version 3.2)."""
    out = HERE / "sump"
    out.mkdir(exist_ok=True)
    if not put({"sump.py": REPO / "sw/rp2350/sump.py", "olsstart.py": TP / "results/2026-11-28-sump/olsstart.py", "sumponce.py": STAGE / "sumponce.py"}):
        return False
    (out / "done").unlink(missing_ok=True)
    cap = subprocess.Popen(["wsl.exe", "-d", DISTRO, "--", "bash", path_wsl(TP / "results/2026-11-28-sump/olscap.sh"), path_wsl(out)], stdout=(out / "olscap.log").open("w"), stderr=subprocess.STDOUT)
    mp("exec", "--no-follow", "import sumponce")
    relay = subprocess.Popen([sys.executable, str(TP / "results/2026-11-28-sump/olsrelay_loop.py"), PORT, "9555", str(out)], stdout=(out / "relay.log").open("w"), stderr=subprocess.STDOUT)
    try:
        cap.wait(timeout=600)
        relay.wait(timeout=20)
    except subprocess.TimeoutExpired:
        pass
    finally:
        cap.kill(); relay.kill()
        mp("soft-reset", quiet=True)
    say((out / "olscap.log").read_text(errors="replace")[-400:])
    if not (out / "cap.bin").exists():
        return False
    raw = (out / "cap.bin").read_bytes()
    unit = len(raw) // 2000                                         # 2,000 samples asked for; sigrok-cli writes 32 channels, 4 bytes a sample
    if len(raw) != 2000 * unit or any(any(raw[i::unit]) for i in range(1, unit)):
        say(f"cap.bin: {len(raw)} bytes is not 2,000 samples of 8 channels")
        return False
    b = raw[::unit]
    edges = lambda bit: [i for i in range(1, len(b)) if (b[i] ^ b[i - 1]) >> bit & 1]
    gaps = lambda e: sorted({y - x for x, y in zip(e, e[1:])})
    fast, slow, rest = edges(2), edges(3), [k for k in (0, 1, 4, 5, 6, 7) if edges(k)]
    say(f"{len(b)} samples; uio[2]: {len(fast)} edges, gaps {gaps(fast)} (50 set); uio[3]: {len(slow)} edges, gaps {gaps(slow)} (500 set); other channels with edges {rest}")
    near = lambda g, n: bool(g) and all(abs(x - n) <= 1 for x in g)
    return len(fast) >= 30 and near(gaps(fast), 50) and near(gaps(slow), 500) and not rest


def s_wired():
    """The files the hand-wired benches read from the Pico: USB, Ethernet and held-out round 1."""
    mp("exec", "import os\nfor d in ('bundles', 'esc_heldout1227', 'esc_heldout1227/bundles'):\n try:\n  os.mkdir(d)\n except OSError:\n  pass", quiet=True)
    names = ("usb_hid", "eth_tx", "eth_trx", "eth_rx_bench", "eth_rx_bench_one", "eth_edges")
    files = {f"bundles/{p.name}": p for n in names for p in sorted((STAGE / "bundles").glob(n + ".*"))}
    files["usbpair.py"] = STAGE / "usbpair.py"; files["bundles/usb_hid_pair.json"] = STAGE / "pairs/usb_hid_pair.json"
    files["esc_heldout1227/heldoutbench.py"] = STAGE / "heldoutbench.py"
    for n in ("spdif_tx", "dht22", "snes_pad", "biss_c", "ps2_host", "microwire_93c46", "mbus_slave"):
        files.update({f"esc_heldout1227/bundles/{p.name}": p for p in sorted((STAGE / "bundles").glob(n + ".*"))})
    return put(files)


STEPS = [("chip", s_chip), ("core", s_core), ("wiring", s_wiring), ("new", s_new), ("bringup", s_bringup), ("pairs", s_pairs), ("firmware", s_firmware), ("judge", s_judge),
         ("refusal", s_refusal), ("learn", s_learn), ("puzzle", s_puzzle), ("loadchecked", s_loadchecked), ("wired", s_wired), ("sump", s_sump)]

if __name__ == "__main__":
    if "--list" in sys.argv:
        print(*(n for n, _ in STEPS)); sys.exit()
    want = [a for a in sys.argv[1:] if not a.startswith("-")] or [n for n, _ in STEPS]
    assert set(want) <= {n for n, _ in STEPS}, want
    log = (HERE / "log-attach.txt").open("a", encoding="utf-8")
    PORT = pico()
    env["ESC_PICO"] = PORT
    attach()
    bad = []
    for name, f in STEPS:
        if name not in want:
            continue
        log = (HERE / f"log-{name}.txt").open("a", encoding="utf-8", newline="\n")
        t = time.time()
        say(f"== {name}, {time.strftime('%d %B %Y, %H:%M:%S')}")
        try:
            ok = f()
        except Exception as e:
            say(f"{type(e).__name__}: {e}")
            ok = False
        line = f"{time.strftime('%H:%M')}  {name:12s} {'PASS' if ok else 'FAIL'}  {time.time() - t:.0f} s"
        say(line)
        with (HERE / "summary.txt").open("a", encoding="utf-8", newline="\n") as s:
            s.write(line + "\n")
        if not ok:
            bad.append(name)
            if name in ("core", "wiring"):
                print("stopped: fix this first"); break
    keep.kill()
    print("\nALL PASS" if not bad else f"\nFAILED: {bad}")
    sys.exit(bool(bad))
