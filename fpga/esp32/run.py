"""run.py: the ESP32 bench (README.md has the wires).

    python run.py                    every step in order; stops if the wiring check fails
    python run.py i2c400 uart        only these steps (each checks the wiring it needs first)
    python run.py flash              the steps with a flash or a display, one or more by name: usboled monitor sniff flash flashpair
    python run.py eeprom eepair      the same with an AT24C256 on the display's two wires, and eekeep after its power has been off
    python run.py --list
    python run.py --sim [steps]      the same steps, short, on the simulated board and a simulated ESP32

Everything goes to build/: logs/<step>.txt, a line a step in summary.txt, and every row in rows.jsonl. ESC_PICO and ESC_ESP32 name the ports (COMx)
where they are not found by themselves."""
import datetime, hashlib, json, os, queue, subprocess, sys, threading, time
from pathlib import Path
H = Path(__file__).resolve().parent; OUT = H / "build"; sys.dont_write_bytecode = True; sys.path.insert(0, str(H))
from espdata import frame, spi_frame
SIM = "--sim" in sys.argv
FULL = dict(stops=1000, slow=300, updates=500, controls=40, lib=400, stream=60000, frames=10000, canstops=1000, canlu=1000, canrx=3000, share=2000, ir=40, back=30)
FULL.update(eepages=512, eestops=64, eereads=256, eealone=16); FULL.update(shows=3000, listen=800, sectors=8, size=4096, line="escapement types this line and draws it 0123456789\n"); SHORT = dict(stops=4, slow=2, updates=5, controls=3, lib=4, stream=120, frames=6, canstops=12, canlu=12, canrx=5, share=6, ir=1, back=1, shows=12, listen=12, sectors=1, size=512, line="ab\n")
SHORT.update(eepages=2, eestops=1, eereads=2, eealone=1)
N = SHORT if SIM else FULL
WAY = "xcvr" if "--xcvr" in sys.argv else "wire"
log = None; rows = []


def say(t):
    print(t[:230], flush=True)
    if log: log.write(t + "\n"); log.flush()


def keep(who, line):
    say(f"{who}: {line}")
    if line.startswith("{"):
        try: r = json.loads(line)
        except ValueError: return None
        rows.append(r)
        with (OUT / ("rows-sim.jsonl" if SIM else "rows.jsonl")).open("a", encoding="utf-8", newline="\n") as f: f.write(json.dumps({"at": f"{datetime.datetime.now():%F %T}", "step": STEP, "from": who, **r}) + "\n")
        return r


class Esp:
    """The ESP32 over its USB serial port. A reader thread keeps every line."""

    def __init__(self, port):
        import serial
        self.s = s = serial.Serial(); s.port, s.baudrate, s.timeout = port, 115200, 0.1; s.dtr = s.rts = False; s.open()   # (its reset circuit hangs on DTR and RTS)
        self.q = queue.Queue(); threading.Thread(target=self.read, daemon=True).start(); time.sleep(1.5); self.drain()
        r = self.cmd("id", "id"); assert "escbench 5" in r["id"], f"{r['id']}: python prep.py esp32 writes the present one"

    def read(self):
        b = b""
        while True:
            try: b += self.s.read(512)
            except Exception: self.q.put(None); return
            while b"\n" in b:
                l, b = b.split(b"\n", 1); l = l.decode(errors="replace").strip()
                if l: self.q.put(l)

    def drain(self, t=0.0):
        got = []; end = time.time() + t
        while True:
            try: l = self.q.get(timeout=max(0.0, end - time.time())) if t else self.q.get_nowait()
            except queue.Empty: return got
            if l is None: raise SystemExit("the ESP32's serial port closed")
            r = keep("esp32", l)
            if r: got.append(r)
            if '"reset"' in l and STEP != "start": raise OSError("the ESP32 restarted during a step")

    def cmd(self, line, want="ok", t=10):
        say("> " + line); self.s.write(line.encode() + b"\n"); end = time.time() + t; self.also = []
        verb = line.split()[0]
        while time.time() < end:
            for r in self.drain(0.05):
                # The I2C task can report "filled" with its own ok while off is waiting for it.
                if want in r and (want != "ok" or r.get("cmd") == verb): return r
                self.also.append(r)
        raise OSError(f"no answer from the ESP32 to {line!r}")

    def wait(self, s): self.drain(s)


class Pico:
    def __init__(self, port):
        from mpremote.transport_serial import SerialTransport
        self.t = SerialTransport(port, 115200); self.t.enter_raw_repl(soft_reset=True); m, c = side(sys.argv[1:]); self.run(f"import sys, json; sys.path.insert(0, '/pb'); import {m}; s = {m}.{c}()")

    def run(self, code):
        """Runs it, keeps its rows as they come and returns them; a Python error there is one here"""
        say(">> " + code[:200]); got, buf = [], [b""]

        def take(b):
            buf[0] += b.replace(b"\x04", b"")
            while b"\n" in buf[0]:
                l, buf[0] = buf[0].split(b"\n", 1); l = l.decode(errors="replace").strip()
                if l:
                    r = keep("pico", l)
                    if r: got.append(r)
        self.t.exec_raw_no_follow(code); out, err = self.t.follow(60, take)
        if err: raise OSError("on the Pico: " + err.decode(errors="replace").strip().splitlines()[-1])
        return got

    def one(self, code, key): return next(r for r in reversed(self.run(code)) if key in r)


STEP = "start"; pico = esp = None


def want(ok, what):
    say(("  ok    " if ok else "  WRONG ") + what); return bool(ok)


# ---------------------------------------------------------------- the steps
WIRES = {22: 2, 21: 3, 16: 0, 17: 1, 25: 4}                         # ESP32 pin: uio
FLASH = {18: 4, 23: 5, 19: 6, 5: 7}                                  # the flash's SCK, MOSI, MISO and /CS
if WAY == "xcvr": WIRES = {k: v for k, v in WIRES.items() if k != 25}  # (a transceiver sits between)


def s_wiring(only=None):
    """The chip in reset; the ESP32 pulls one line low at a time, and only that one may fall at the Pico. Then the pull-ups."""
    pico.run("s.rest()"); esp.cmd("off"); ok = True
    for p, u in {**WIRES, **FLASH}.items():
        if p not in (only or WIRES): continue
        esp.cmd(f"low {p}"); v = pico.one("s.say(uio=s.levels(True))", "uio")["uio"]
        low = [k for k in range(8) if not v >> k & 1 and k in {(FLASH if p in FLASH else WIRES)[q] for q in (only or WIRES)}]
        ok &= want(low == [u], f"ESP32 pin {p} low: uio[{u}] low and no other" + ("" if low == [u] else f"; low at the Pico: {['uio[%d]' % k for k in low] or 'none'}"))
    esp.cmd("off"); r = esp.cmd("lines", "lines")["lines"]
    for p, name in ((22, "SCL"), (21, "SDA")) + (((25, "the CAN line"),) if WAY == "wire" else ()):
        if only and p not in only: continue
        ok &= want(r[str(p)] == [1, 1], f"{name} (ESP32 pin {p}) has a pull-up to 3.3 V")
    return ok


def i2c_run(khz, seed, job, gap=60):
    pico.run("s.open('ee', True)"); esp.cmd(f"i2c {khz} {seed} {gap}"); esp.wait(0.5 if not SIM else 0.0042 * 400 / khz)
    first = esp.cmd("stat", "job"); p = pico.one(job, "takeovers" if "i2c" in job else "updates"); e, m = i2c_end(); c = pico.one("s.close()", "closed")
    clean = not (e["bad_ops"] or e["nack"] or e["timeout"] or e["other"] or e["wrong"])
    ok = want(first["ready"], "the memory was filled and read back before the first takeover")
    ok &= want(p["bad"] == 0, f"the pair: {json.dumps(p)[:160]}")
    ok &= want(clean, f"the ESP32: {e['ops']} transfers, {e['bytes']} bytes, {e['bad_ops']} with an error, {e['wrong']} wrong bytes")
    ok &= want(m["read_at_end"] and m["differ_at_end"] == 0 and c["tape"] == m["memory"], "the 256 bytes on the chip's tape, as read over the bus at the end, and as the ESP32 wrote them are the same")
    return ok & want(c["fault"] == 0 and c["tripwires"] == 0, "no fault, tripwires clear"), p, e


def i2c_end():
    reply = esp.cmd("off")
    if not reply["ok"]: raise OSError(f"I2C shutdown: {reply}")
    rows = [r for r in esp.also if r.get("job") == "i2c"]
    counts = [r for r in rows if "ops" in r]
    memory = [r for r in rows if "memory" in r]
    if len(counts) != 1 or len(memory) != 1:
        raise OSError(f"I2C shutdown: expected one final count and one memory report, got {len(counts)} and {len(memory)}")
    if counts[0].get("running") is not False: raise OSError("I2C shutdown: the ESP32 did not confirm the job stopped")
    return counts[0], memory[0]


def s_i2c400():
    """24C02 at 400 kHz: random writes and reads by the ESP32's controller while the copy that drives is stopped, or swapped, again and again"""
    ok, p, e = i2c_run(400, 11, f"s.i2c({N['stops']}, 1)"); return ok & want(SIM or p["in_byte"] >= p["stops"] // 4, f"{p['in_byte']} of {p['stops']} stops fell inside a byte, {p['in_transfer']} inside a transfer")


def s_i2c100():
    return i2c_run(100, 12, f"s.i2c({N['slow']}, 2, settle=8, watch=10, quiet=1024)", gap=120)[0]


def s_update():
    """A program written into the copy that rests, joined to the traffic and swapped in, again and again: two builds, one a tick slower"""
    ok, p, e = i2c_run(400, 13, f"s.update({N['updates']})"); k = p["kinds"]
    return ok & want(p["another_build_shows"] >= 0.9 * (k["ab"] + k["ba"]), f"the other build shows on the pins: the chip flags it in {p['another_build_shows']} of {k['ab'] + k['ba']}")


def s_i2calone():
    """The control: the same program without an understudy, stopped the same way. The ESP32 must see every stop"""
    pico.run("s.open('ee')"); esp.cmd("i2c 400 14 40"); esp.wait(0.5 if not SIM else 0.0035); pico.run(f"s.alone({N['controls']})" if not SIM else f"s.alone({N['controls']}, every_ms=4)")
    e, m = i2c_end(); pico.run("s.close()")
    return want(e["ready"] and e["bad_ops"] >= 0.9 * N["controls"], f"{e['bad_ops']} transfers with an error for {N['controls']} stops ({e['nack']} not acknowledged, {e['timeout']} timed out)")


def used(work, *then):
    """What work() returns, and the bench put away whatever came of it: the two wires still, the ESP32's job ended, `then` ((call, key) for the Pico)
    and the chip stopped. Each of these is tried even if another fails, and the first error of all is the one that is raised"""
    first = r = None; got = []
    try: r = work()
    except BaseException as x: first = x
    for f in [lambda: pico.run("s.loose(False)"), i2c_end] + [lambda a=a: pico.one(*a) for a in then + (("s.close()", "closed"),)]:
        try: got.append(f())
        except BaseException as x: say(f"  while the bench is put away: {type(x).__name__}: {x}"); first = first or x
    if first is not None: raise first
    return (r, *got[1:])


def s_repair():
    """The program with the fault this bench found on 26 December is corrected while the ESP32 uses it. The Pico moves the two unused pins"""
    T = 3 if not SIM else 0.004; ok = True; asked = "i2c 400 31 60 4"                  # a current-address read after every fourth read
    bad = lambda e: e["bad_ops"] + e["wrong"] + e["nack"] + e["timeout"] + e["other"]
    for name, what, faulty in (("eeold", "3.4.2's program alone", True), ("eefix", "3.4.2's program driving, the corrected one silent", True), ("ee", "the corrected program alone", False)):
        def control():
            pico.run(f"s.open('{name}')"); pico.run("s.loose(False)"); esp.cmd(f"tries {401 if faulty else 400}")    # (401: without the driver's messages, which would fill the line)
            esp.cmd(asked); esp.wait(0.5 if not SIM else 0.0045); first = esp.cmd("stat", "job"); pico.run("s.loose(True)"); esp.wait(T); return first
        first, (e, m), _ = used(control)
        ok &= want(first["ready"] and not bad(first) and (bad(e) > 0) == faulty, f"{what}: {e['ops']} transfers, {e['bad_ops']} with an error, {e['wrong']} wrong bytes")
    if not ok: return want(False, "the repair is not tried: a run before it did not go as it has to")
    was = None; calm = 0

    def stage(what, good, call=None, key=None, wait=T):
        nonlocal was
        try: r = pico.one(call, key) if call else None
        except StopIteration: say(f"  no answer to {call}"); return want(False, f"{what}: unknown; now {json.dumps(pico.one('s.look()', 'state')['state'])}")
        esp.wait(wait); e = esp.cmd("stat", "job"); n = e["ops"] - was["ops"]; was = e                          # (two transfers in a row have one with an address, which sets all that a new copy does not know)
        return want(good(r) and n > 1 and not bad(e), f"{what}: {n} transfers meanwhile, {bad(e)} errors, at most {e['most_us']} us from one end to the next" + (f"; {json.dumps(r)}" if r else ""))

    def repair():
        """Each stage only after the one before: the copy that drives keeps the pins if anything is not as it has to be"""
        nonlocal was, calm
        pico.run("s.open('eefix')"); pico.run("s.loose(False)"); d = pico.one("s.first()", "driver"); esp.cmd(asked); esp.wait(0.5 if not SIM else 0.0045); was = esp.cmd("stat", "job"); calm = was["most_us"]
        if not want(d["driver"] == 1 and was["ready"] and not bad(was), "the corrected copy drives, and the memory was filled and read back"): return False
        pico.run("s.loose(True)")
        return (stage("the faulty copy runs in silence", lambda r: True) and stage("and the chip says that the two differ", lambda r: r["state"]["differ"] and r["state"]["driver"] == 1, "s.look()", "state", 0.01 if not SIM else 0.001)
                and stage("a trap in the silent copy", lambda r: r["caught"] and r["before"] >> 2 & 1 and not r["after"] >> 2 & 1 and r["driver"] == 1, "s.trap()" if not SIM else "s.trap(40)", "caught", 0.01 if not SIM else 0.001)
                and stage("the corrected program in its place", lambda r: r["state"] == {"driver": 1, "live": [0, 1], "differ": False, "swapping": False}, "s.fix()" if not SIM else "s.fix(1, 2)", "starts", 0)
                and stage("it takes the pins", lambda r: r["driver"] == 0 and "refused" not in r, "s.swap()", "driver") and stage("and keeps in step", lambda r: r["state"] == {"driver": 0, "live": [0, 1], "differ": False, "swapping": False}, "s.look()", "state", T / 2))
    ok, (e, m), c = used(repair)
    ok &= want(not bad(e) and m["read_at_end"] and m["differ_at_end"] == 0 and c["tape"] == m["memory"], f"in all {e['ops']} transfers, {e['cur']} of them from the current address, {bad(e)} errors; the 256 bytes at the end are the same on both sides")
    return ok & want(c["fault"] == 0 and c["tripwires"] == 0, f"no fault, tripwires clear; the longest wait before the pins moved was {calm} us")


def faulty_beside_good(asked):
    """The pair of the repair, the corrected copy driving and the two unused pins moving, and the ESP32 at work on it"""
    pico.run("s.open('eefix')"); pico.run("s.loose(False)"); d = pico.one("s.first()", "driver"); esp.cmd("tries 400"); esp.cmd(asked)
    esp.wait(0.5 if not SIM else 0.0045); e = esp.cmd("stat", "job"); ok = d["driver"] == 1 and bool(e["ready"]) and not errors(e)
    if ok: pico.run("s.loose(True)")
    return ok, e


def errors(e): return e["bad_ops"] + e["wrong"] + e["nack"] + e["timeout"] + e["other"]


def s_cuts():
    """A host dies at every frame and every word of the repair's installation, and another one finishes it, while the ESP32 uses the memory"""
    def work():
        ok, calm = faulty_beside_good("i2c 400 32 60 4")
        return calm, want(ok, "the corrected copy drives, and the memory was filled and read back") and pico.run(f"s.cuts({80 if SIM else 1})")
    (calm, rs), (e, m), c = used(work)
    if not rs: return False
    a, r = next(x for x in rs if "places" in x), next(x for x in rs if "cut" in x)
    ok = want(r["bad"] is None and r["cut"] >= 0.9 * a["places"], f"{r['cut']} installations of {a['frames']} frames and {a['words']} words cut off, each at another place, and all finished by the next host: {json.dumps(r)}")
    ok &= want(not errors(e) and m["read_at_end"] and m["differ_at_end"] == 0 and c["tape"] == m["memory"], f"the ESP32: {e['ops']} transfers, {e['cur']} of them from the current address, {errors(e)} errors, at most {e['most_us']} us from one end to the next ({calm['most_us']} before); the 256 bytes at the end are the same on both sides")
    return ok & want(c["fault"] == 0 and c["tripwires"] == 0, "no fault, tripwires clear")


def s_soak():
    """Hours of it without a pause, half a minute each of four kinds in turn (esprepair.py, soak): nothing but the traffic; stops alone; stops, swaps and restarts; and
    those with the page written anew. An error of the ESP32's does not end it: it is counted for its kind, with the operations around it.
    --hours=N, --kind=K for one kind alone, --once for version 4.0's program"""
    opt = lambda n, d: next((float(a.split("=")[1]) for a in sys.argv if a.startswith(f"--{n}=")), d); hours, only = opt("hours", 0.05), int(opt("kind", -1)); one = "--once" in sys.argv
    K = [dict(stops=0, swaps=0, updates=0, starts=0, transfers=0, lost=0, other=0) for _ in range(4)]; to = [0, 0]; away = 0; t0 = time.time()

    def work():
        nonlocal to, away, t0
        pico.run(f"s.open('{'eeonce' if one else 'ee'}', True)"); pico.run("s.loose(True)"); esp.cmd("tries 400"); esp.cmd("i2c 400 33 60 4"); esp.wait(0.5 if not SIM else 0.0045); e = esp.cmd("stat", "job")
        ok = want(e["ready"] and not errors(e), "the memory was filled and read back, " + ("with version 4.0's program, which stores a byte once" if one else "with the program that stores a byte twice"))
        if not SIM and os.name == "nt": import ctypes; ctypes.windll.kernel32.SetThreadExecutionState(0x80000001)        # the laptop stays awake
        t0 = time.time(); n = 0; was = e
        while ok and time.time() - t0 < hours * 3600:
            kind = only if only >= 0 else n % 4; r = pico.one(f"s.soak({30 if not SIM else 0.03}, {n}, {kind})", "soaked"); n += 1; e = esp.cmd("stat", "job"); k = K[kind]; away = max(away, r["most_away_us"]); to = [a + b for a, b in zip(to, r["to"])]
            for x in ("stops", "swaps", "updates", "starts"): k[x] += r[x]
            k["transfers"] += e["ops"] - was["ops"]; k["lost"] += e["old"] - was["old"]; new = errors(e) - errors(was) - (e["old"] - was["old"]); k["other"] += new
            if new:
                for x in esp.also:
                    if "ms" in x and x.get("ev") == "i2c" and not x.get("old") == x.get("got", -1): pico.run(f"s.near({x['ms'] - was['ms']})")
            ok &= r["bad"] is None and e["running"] and e["ops"] > was["ops"] and not r["tripwires"] and sum(x["other"] for x in K) < 100; was = e
            if n % 12 == 1 or new or not ok: say(f"  {datetime.datetime.now():%H:%M}  {(time.time() - t0) / 3600:.2f} h  {sum(to)} takeovers, {e['ops']} transfers; " + "; ".join(f"kind {i}: {x['stops']} stops, {x['swaps'] + x['updates']} swaps, {x['transfers']} transfers, {x['lost']} lost, {x['other']} other" for i, x in enumerate(K)))
        return ok, time.time() - t0
    (ok, s), (e, m), p, c = used(work, ("s.pages()", "pages_wrong")); lost, other = (sum(x[y] for x in K) for y in ("lost", "other"))
    ok = want(ok, f"{s / 3600:.2f} hours, {sum(to)} takeovers, {to[0]} to context 0 and {to[1]} to context 1; a stopped copy was away for {away / 1000:.1f} ms at most") & ok
    for i, x in enumerate(K): say(f"  kind {i}: {json.dumps(x)}")
    ok &= want(not other and (one or not lost) and m["read_at_end"] and m["differ_at_end"] == 0 and c["tape"] == m["memory"], f"the ESP32: {e['ops']} transfers, {e['cur']} of them from the current address, {e['bytes']} bytes, {lost} bytes with their old value and {other} other errors; the 256 bytes at the end are the same on both sides: {c['tape'] == m['memory']}")
    ok &= want(not p["pages_wrong"], f"both pages read back as they were written: {p['pages_wrong']} words are not")
    return ok & want(c["fault"] == 0 and c["tripwires"] == 0, f"no fault, tripwires clear; the chip's 32-bit tick counter went round {int(s * 25e6 / 2 ** 32)} times")


def s_four():
    """Two UART streams, each sent by a pair, and received by two of the ESP32's UARTs, while every page of the program store is changed from one program
    to the other and back (scripts/four_pages.py). To compare: the streams alone, and with the same pauses and no change. --rounds=N, of four pages each"""
    assert not SIM, "scripts/four_pages.py is the simulation of this step"
    rounds = next((int(a.split("=")[1]) for a in sys.argv if a.startswith("--rounds=")), 1000); clean = lambda e: not any(e[k][i] for k in ("wrong", "missed", "framing", "overflow") for i in (0, 1))
    pico.run("s.open('four')"); esp.cmd("two 115200 61 62 164"); pico.run("s.ready(61, 62)"); w = pico.one("s.go(20, 2)", "kind"); esp.cmd("stat", "job"); work = sum(w["writing_us"]) // 2; ok = True; was = [0, 0]
    for kind, what, code in ((0, "the streams alone", f"s.go({rounds}, 0, {work + 3360})"), (1, "the same pauses, nothing changed", f"s.go({rounds}, 1, {work})"), (2, "every page changed", f"s.go({rounds | 1}, 2)")):
        was = pico.one("s.say(at=s.sent)", "at")["at"]; r = pico.one(code, "kind"); e = esp.cmd("stat", "job"); n = [a - b for a, b in zip(r["sent"], was)]
        ok &= want(clean(e), f"{what}: {n[0]} and {n[1]} bytes in {r['ms'] / 1000:.1f} s, none wrong, missing or out of order; {r['pages']} pages changed; the longest from one byte to the next, of those up to 20 ms, {e['most_us'][0]} and {e['most_us'][1]} us; gaps by slots {e['gaps']}, longer than 20 ms {e['breaks']}")
    ok &= want(r["drivers"] == [0, 2] and not any(r["differ"]), f"the last copies written drive: {r['drivers']}, the flags clear")
    d = pico.one(f"s.end({rounds | 1})", "ended"); esp.wait(0.1); e = esp.cmd("off", "ok"); e = next(x for x in esp.also if x.get("job") == "two")
    ok &= want(e["got"] == e["good"] == d["sent"] and clean(e), f"in all {d['sent'][0]} and {d['sent'][1]} bytes sent and as many received right")
    ok &= want(d["program"] == "B" and d["words_not_as_written"] == [0, 0, 0, 0] and not d["fault"] and not d["tripwires"], f"all four pages hold program B, word for word: {d['words_not_as_written']}; no fault, tripwires clear")
    pico.run("s.open('four')"); esp.cmd("two 115200 61 62 164"); pico.run("s.ready(61, 62)"); pico.run("s.serve(50000)"); pico.run("s.wrong(0, 'bit')"); pico.run("s.wrong(1, 'skip')"); d = pico.one("s.end()", "ended"); esp.wait(0.1); esp.cmd("off", "ok"); e = next(x for x in esp.also if x.get("job") == "two")
    return ok & want((e["wrong"], e["missed"]) == ([1, 0], [0, 1]), f"the control, one bit changed in the first stream and a byte left out of the second on purpose: wrong {e['wrong']}, missing {e['missed']}")


def s_tally():
    """Numbered commands over a UART (scripts/once.py): the ESP32 sends 1 to 127 in each session, does not take one answer in eight and sends that request again, while
    the driving copy is stopped and started again. To compare: one copy alone, and a program that does a repeated command again. --rounds=N sessions"""
    assert not SIM, "scripts/once.py is the simulation of this step"
    rounds = next((int(a.split("=")[1]) for a in sys.argv if a.startswith("--rounds=")), 100); ok = True
    for name, pair, n, what in (("tally", True, rounds, "the driving copy of a pair stopped"), ("tally", False, max(5, rounds // 10), "one copy alone stopped"), ("tallybad", True, 5, "a program that does a repeated command again")):
        pico.run(f"s.open('{name}', {pair}, False)"); t = dict(asked=0, answers=0, not_taken=0, no_answer=0, wrong=0, stops=0, done=0); bad = 0; to = [0, 0]; f = None
        for i in range(n):
            pico.run("s.fresh()"); esp.cmd(f"tally {100 + i} 127"); p = pico.one(f"s.stops({i}, {pair})", "stops"); end = time.time() + 15
            while not (e := esp.cmd("stat", "job"))["over"] and time.time() < end: esp.wait(0.1)
            w = pico.one("s.word()", "last"); esp.cmd("off"); f = f or (e["first_wrong"] if e["wrong"] else None)
            for k in t: t[k] += p[k] if k == "stops" else e[k]
            to = [a + b for a, b in zip(to, p["to"])]; bad += (w["last"], w["value"]) != (127, 167) or e["done"] != 127 or bool(w["fault"] or w["tripwires"]) or not e["over"]
        good = not bad and not t["wrong"] and t["done"] == 127 * n
        if name == "tallybad": ok &= want(t["wrong"] and bad == n, f"the control, {what}: {t['wrong']} wrong answers in {t['answers']}, the first (asked, right, got) {f}, and the count wrong at the end of {bad} sessions of {n}")
        else: ok &= want(good and (t["no_answer"] == 0 if pair else t["no_answer"] > 0), f"{what}: {n} sessions, {t['done']} commands, each done once; {t['asked']} requests, {t['not_taken']} answers not taken and asked for again, {t['no_answer']} requests without an answer, {t['wrong']} wrong answers; {t['stops']} stops, pins to {to}")
    return ok


RATES = [(b, 25) for b in (9600, 19200, 38400, 57600, 115200, 230400, 460800)] + [(b, 50) for b in (9600, 115200, 460800, 921600)]


def s_uart():
    """Each rate: the library's sender and receiver byte by byte, then bursts of 4,096 bytes without a pause that the chip sends back"""
    ok = True
    for baud, clk in (RATES if not SIM else ((460800, 25), (921600, 50))):
        esp.cmd(f"uopen {baud}"); pico.run(f"s.open('lib_{baud}_{clk}')"); esp.cmd("uecho"); p = pico.one(f"s.uart({N['lib'] if baud > 20000 else min(N['lib'], 200)}, {baud})", "uart"); esp.cmd("off")
        n = min(N["stream"], baud * 2) if not SIM else N["stream"]; esp.cmd(f"uopen {baud}"); pico.run(f"s.open('echo_{baud}_{clk}')"); esp.cmd(f"urun {baud} {n} 4096"); e = uart_done(n, baud); esp.cmd("off"); c = pico.one("s.close()", "closed")
        ok &= want(p["bad"] == 0, f"{baud} baud, chip at {clk} MHz: {p['bytes']} bytes there and back, {p['bad']} bad")
        ok &= want(e["good"] == n and e["wrong"] == e["framing"] == e["overflow"] == 0 and not c["fault"] and not c["tripwires"], f"{baud} baud, chip at {clk} MHz: {e['good']} of {n} back in bursts, {e['wrong']} wrong, {e['framing']} framing errors")
    esp.cmd(f"uopen {int(460800 * 1.08)}"); pico.run("s.open('echo_460800_25')"); esp.cmd(f"urun 5 {N['stream'] // 6} 4096"); e = uart_done(N["stream"] // 6, 460800); esp.cmd("off"); pico.run("s.close()")
    return ok & want(e["good"] < e["sent"] and (e["wrong"] or e["framing"] or e["got"] < e["sent"]), f"the control, the ESP32 8% fast: {e['good']} of {e['sent']} right")


def uart_done(n, baud):
    end = time.time() + 30 + 40 * n / baud
    while time.time() < end:
        esp.wait(0.3 if not SIM else 0.002); e = esp.cmd("stat", "job")
        if e["done"]: return e
    raise OSError("the UART run did not end")


def nec(w): a, c = w & 255, w >> 8 & 255; return a | (a ^ 255) << 8 | c << 16 | (c ^ 255) << 24


def s_ir():
    """NEC both ways over a wire: nec_tx's frames with their 38 kHz carrier, timed by the ESP32's capture unit; its frames to nec_rx"""
    import random
    r = random.Random(5); pico.run("s.open('nec')"); esp.cmd("iropen"); words = [r.randrange(1 << 16) for _ in range(N["ir"])]
    p = pico.one(f"s.ir({words}, {400 + 110 * len(words)})", "sent"); esp.wait(0.1 if not SIM else 0.03); e = esp.cmd("stat", "job"); got = [x for x in rows[-400:] if x.get("ev") == "nec"][-len(words):] if e["frames"] else []
    ok = want([int(x["word"], 16) for x in got] == [nec(w) for w in words] and p["sent"] == len(words), f"the chip sent {p['sent']} frames, the ESP32 decoded {len(got)}, all as sent")
    if got:
        per = [min(x["period_ns"][0] for x in got), max(x["period_ns"][1] for x in got)]; on = [min(x["on_ns"][0] for x in got), max(x["on_ns"][1] for x in got)]; n = {(x["lead"], x["pulses"]) for x in got}
        ok &= want(26000 < per[0] and per[1] < 26700 and 8500 < on[0] and on[1] < 9100 and n == {(342, 22)}, f"carrier period {per[0]} to {per[1]} ns (26,316 is 38 kHz), pulses {on[0]} to {on[1]} ns, leader and bit pulses {sorted(n)}")
        ok &= want(e["lost_edges"] == e["lost_bursts"] == e["bad_shape"] == 0, "no edge lost")
    for percent, reads in ((100, True), (107, True), (93, True), (125, False)):
        k = N["back"] if percent == 100 else min(N["back"], 5); good = 0
        for _ in range(k):
            w = r.randrange(1 << 16); esp.cmd(f"irtx {nec(w):x} {percent} 0 {60 if not SIM else 1}"); g = pico.one(f"s.ir([], {200 if not SIM else 92})", "sent")["got"]; good += g == [f"{(w >> 8) << 16 | w & 255:08x}"]
            if not reads: good -= bool(g) - (not g)                  # the control: nothing may come
        ok &= want(good == k, f"the ESP32's frames at {percent}% of their length: nec_rx {'reads' if reads else 'refuses'} {good} of {k}")
    esp.cmd("irtx " + f"{nec(0x5A):x} 100 2 {60 if not SIM else 1}") if not SIM else None
    if not SIM: g = pico.one("s.ir([], 500)", "sent")["got"]; ok &= want(g == ["0000005a", "80000000", "80000000"], f"a held key, a frame and two repeat codes: {g}")
    esp.cmd("off"); c = pico.one("s.close()", "closed"); return ok & want(not c["fault"] and not c["tripwires"], "no fault, tripwires clear")


CANP = "25 25" if WAY == "wire" else "25 26"


def can_tx(name, kbps, seed, call, mode="ack"):
    pico.run(f"s.open('{name}_{WAY}', {'True' if 'takeovers' in call else 'False'}, start=False)"); esp.cmd(f"canopen {kbps} {mode} {CANP} {seed} 0"); pico.run("s.h.start()"); p = pico.one(call, "frames" if "s.can(" in call else "stopped")
    esp.wait(0.05 if not SIM else 0.001); e = esp.cmd("stat", "job"); esp.cmd("off"); c = pico.one("s.close()", "closed"); return p, e, not c["fault"] and not c["tripwires"]


def can_ok(p, e, still, n, what):
    ok = want(p["as_wanted"] == n and not p["bad"], f"{what}: {p['as_wanted']} of {n} frames acknowledged, {p['takeovers']} takeovers, {p['in_frame']} of them inside a frame")
    return ok & want(e["good"] == n and not (e["missed"] or e["twice"] or e["wrong"] or e["bus_errors"] or e["rec"]), f"the ESP32: {e['good']} frames right, {e['missed']} missed, {e['twice']} twice, {e['wrong']} wrong, {e['bus_errors']} bus errors, error counter {e['rec']}") & want(still, "no fault, tripwires clear")


def s_can():
    """can_tx.asm at 250 kbit/s, 0 to 8 random bytes: the ESP32's CAN controller acknowledges and checks each frame. Then three controls"""
    n = N["frames"]; ok = can_ok(*can_tx("can", 250, 21, f"s.can({n}, 21)"), n, "can_tx, 250 kbit/s"); m = 20 if not SIM else 3
    p, e, _ = can_tx("can", 250, 22, f"s.can({m}, 22, want=0)", "listen"); ok &= want(p["as_wanted"] == m and e["good"] == m, f"control, the ESP32 only listens: {p['as_wanted']} of {m} reported as not acknowledged, {e['good']} heard")
    p, e, _ = can_tx("canbad", 250, 23, f"s.can({m}, 23, gap_us=2000, want=0)"); ok &= want(p["as_wanted"] == m and e["good"] == 0, f"control, a wrong CRC: {p['as_wanted']} of {m} not acknowledged, {e['bus_errors']} bus errors at the ESP32")
    p, e, _ = can_tx("canfast", 250, 24, f"s.can({m}, 24, gap_us=2000, want=0)"); return ok & want(e["good"] <= m // 4 and e["bus_errors"] > 0, f"control, 5% fast: {e['good']} of {m} frames good at the ESP32, {e['bus_errors']} bus errors")


def s_canpair():
    """The copy that drives stopped once in every frame, at 250 kbit/s and on the line unit up to 1 Mbit/s; then the same stops without an understudy"""
    n = N["canstops"]; r = can_tx("can", 250, 31, f"s.can({n}, 31, takeovers=True, together=True)"); ok = can_ok(*r, n, "can_tx with takeovers") & want(r[0]["in_frame"] >= n // 10 or SIM, f"{r[0]['in_frame']} takeovers inside a frame, by bits from its start: {r[0]['by_ten_bits']}")
    for kbps in (500, 1000): n = N["canlu"]; r = can_tx(f"canlu_{kbps}", kbps, 32, f"s.can({n}, 32, takeovers=True)"); ok &= can_ok(*r, n, f"can_tx_lu, {kbps} kbit/s, with takeovers") & want(r[0]["in_frame"] >= n // 10 or SIM, f"{r[0]['in_frame']} takeovers inside a frame, by bits from its start: {r[0]['by_ten_bits']}")
    p, e, _ = can_tx("can", 250, 33, f"s.can_stops({N['controls'] + (30 if not SIM else 12)}, 33)"); lost = p["frames"] - e["good"]
    return ok & want(lost >= p["stopped"] // 2 and p["finished"] < p["stopped"], f"control, no understudy: {lost} of {p['stopped']} stopped frames lost, {e['bus_errors']} bus errors at the ESP32")


def s_canrx():
    """The ESP32 sends, standard and extended identifiers mixed, and can_rx.asm reads (it never acknowledges, so the ESP32 is told not to wait for one)"""
    ok = True
    for kbps in (250, 500, 1000):
        got = dict(received=0, missed=0, wrong=0, crc=0); sent = errors = 0; n = N["canrx"] if SIM else N["canrx"] // 2; still = True
        for part in range(1 if SIM else 2):                         # (the Pico has room for the words of 1,500 frames)
            seed = 40 + kbps + part; pico.run(f"s.open('canrx_{kbps}_{WAY}')"); esp.cmd(f"canopen {kbps} self {CANP} 0 0"); esp.cmd(f"cantx {seed} {n} 4000 1 {700 if not SIM else 1}")
            p = pico.one(f"s.canrx({seed}, {n}, {n * 16 + 2000})", "received"); esp.wait(0.02 if not SIM else 0.001); e = esp.cmd("stat", "job"); esp.cmd("off"); c = pico.one("s.close()", "closed")
            got = {k: got[k] + p[k] for k in got}; sent += e["sent"]; errors += e["bus_errors"]; still &= not c["fault"]
        n = N["canrx"]; ok &= want(got["received"] == n == sent and not (got["wrong"] or got["crc"] or got["missed"] or errors) and still, f"{kbps} kbit/s: the ESP32 sent {sent}, can_rx read {got['received']} of {n}, {got['wrong']} wrong, {got['crc']} CRC errors")
    return ok


def node():
    """The third node (third_node/): a Pico that runs can2040 from its RAM. One line in, one JSON object back"""
    import serial
    from serial.tools import list_ports
    p = os.environ.get("ESC_NODE") or [x.device for x in list_ports.comports() if x.vid == 0x2E8A and x.pid in (9, 10)]
    if not isinstance(p, str):
        if len(p) != 1: raise OSError(f"third nodes found: {p}; hold BOOTSEL while plugging it in and copy thirdnode.uf2 to it")
        p = p[0]
    s = serial.Serial(p, 115200, timeout=0.2)

    def cmd(line, want="ok"):
        say("node< " + line); s.write(line.encode() + b"\n"); end = time.time() + 5
        while time.time() < end:
            l = s.readline().decode(errors="replace").strip(); r = keep("node", l) if l else None
            if r and want in r: return r
        raise OSError(f"no answer from the third node to {line!r}")
    cmd("id", "id"); return cmd


def s_canshare(kinds=((250, False, False), (500, False, False), (1000, False, False), (500, True, False), (1000, True, False), (500, False, True), (1000, False, True))):
    """can_tx_lu on a busy bus: the ESP32 always has its next frame waiting, and in the last two runs a third node too. Each node acknowledges the others; the
    ESP32 checks the chip's frames, the third node all. A node that starts in the 20 ticks or so between the chip's last look at the bus and its own start is not
    seen; the frame then fails, some node signals it, and the chip has to send it again"""
    third = node(); ok = True; n = N["share"]
    for kbps, stops, three in kinds:
        a, b = 60 + kbps // 250, 70 + kbps // 250; pico.run(f"s.open('canlu_{kbps}_{WAY}', {stops}, start=False)"); third(f"open {kbps} {a} {b}"); esp.cmd(f"canopen {kbps} share {CANP} {a} 2"); pico.run("s.h.start()")
        esp.cmd(f"cantx {b} 1000000 0 3 1"); three and third(f"tx {b + 9} 1000000"); p = pico.one(f"s.share({n}, {a}, 2, {stops})", "shared"); e = esp.cmd("off", "ok") and next(r for r in reversed(esp.also) if r.get("job") == "can"); time.sleep(0.2); t = third("stat", "job"); third(f"open {kbps} 0 0"); c = pico.one("s.close()", "closed")     # (it is quiet again)
        what = f"{kbps} kbit/s" + (f", the chip's driving copy stopped {p['takeovers']} times" if stops else "") + (", three senders" if three else "")
        ok &= want(p["acknowledged"] == n and not (p["other"] or p["silent"] or p["bad"]), f"{what}: the chip sent {p['acknowledged']} of {n} frames beside {e['sent']} of the ESP32's" + (f" and {t['sent']} of the third node's" if three else ""))
        ok &= want(e["good"] == n and not (e["missed"] or e["twice"] or e["wrong"]) and t["a"] == [n, 0, 0, 0], f"  the ESP32 has {e['good']} of the chip's right, the third node {t['a'][0]}")
        ok &= want(t["b"][0] - e["sent"] in (0, 1) and not any(t["b"][1:]), f"  the third node has {t['b'][0]} of the ESP32's right, {t['b'][1]} missing")
        ok &= want(e["arb"] > 0 and e["bus_errors"] - e["arb"] < n // 100 and not (e["passive"] or e["off"]), f"  the ESP32 gave way {e['arb']} times and saw {e['bus_errors'] - e['arb']} frames fail, sent again since") & want(not c["fault"] and not c["tripwires"], "  no fault, tripwires clear")
    return ok


# ---------------------------------------------------------------- a bus monitor, a listener, a flash, and a keyboard with a display
def s_monitor():
    """i2c_timing listens while the ESP32 writes to the SSD1306, at 100 kHz and at 400. The ESP32 counts its own clocks, and the Pico records the wires a
    sample a tick: the chip must report what they show and nothing else. Then a clock that the ESP32 holds low"""
    ok = True; rules = ("clock high", "clock low", "data setup", "clock period")
    for khz, name, limit in ((100, "mon_std", (100, 117, 6, 250)), (400, "mon_std", (100, 117, 6, 250)), (400, "mon_std", (100, 117, 6, 250)), (400, "mon_fast", (15, 32, 2, 62)), (100, "mon_fast", (15, 32, 2, 62))):
        what = f"{khz} kHz against {'Standard' if name == 'mon_std' else 'Fast'}-mode's limits"; n = N["shows"] // (4 if khz == 100 else 2 if name == "mon_std" else 1)      # (two halves: the Pico keeps 2,730 reports)
        want(esp.cmd(f"oled {khz} 31 {60 if khz == 400 else 200}")["ok"], "the display acknowledges its address"); pico.run(f"s.open('{name}')"); esp.cmd(f"oledgo {n} {300 if not SIM else 0}")
        r = pico.one(f"s.reports({n * 4 + 3000 if not SIM else 14})", "reports"); e = esp.cmd("stat", "job"); esp.cmd("oledgo 0 0"); w = pico.one(f"s.shortest({40 if not SIM else 2})", "shortest"); esp.cmd("off"); c = pico.one("s.close()", "closed")
        ok &= want(e["done"] and not e["bad"] and w["clocks"] > 50 and r["room"] and not r["bad"], f"{what}: {e['ops']} writes, {e['clocks']} clocks, none refused by the display")
        for k in range(4):
            seen, m = r["counts"][k], w["shortest"][k]; short = m is not None and m < limit[k]
            if seen and r["least"][k] is None: ok &= want(short and r["counts"][k - 2], f"  {rules[k]}: {seen} reports, each together with one of {rules[k - 2]}, whose interval the record keeps; on the wire {m}, the limit {limit[k]}"); continue
            line = f"  {rules[k]}: {seen} reports, the shortest {r['least'][k] if seen else '-'} ticks of 40 ns; on the wire {m}, the limit {limit[k]}"
            ok &= want(abs(r["least"][k] - m) <= 5 if seen else not short or limit[k] - m <= 3, line)
        if khz == 400 and name == "mon_std": ok &= want(0.99 * e["clocks"] <= r["counts"][0] <= e["clocks"], f"  every clock is too short for Standard-mode: {r['counts'][0]} counted of {e['clocks']} sent")
        if khz == 100: ok &= want(sum(r["counts"]) == 0 or name == "mon_std", f"  {sum(r['counts'])} reports in all, {r['times_late']} of a clock held too long")
        ok &= want(not c["fault"] and not c["tripwires"], "  no fault, tripwires clear")
    esp.cmd("off"); pico.run("s.open('mon_std')"); esp.wait(0.05 if not SIM else 0.0001); esp.cmd("low 22"); r = pico.one(f"s.reports({1500 if not SIM else 8})", "reports"); esp.cmd("off"); pico.run("s.close()")
    return ok & want(r["late"][:1] == [[1, 25000]] and r["times_late"] == 1, f"SCL held low: {r['times_late']} report, after {r['late'][0][1] * 40 // 1000 if r['late'] else '-'} us")


def s_sniff():
    """spi_sniff listens while the ESP32 reads a W25Q flash, at three clocks: the chip must report every byte that the ESP32 sent, and nothing of a frame
    whose /CS stays high. The control is a frame with one bit changed. Then the ESP32 writes 4 KB, and the chip's report has to hold them"""
    ok = True; n = N["listen"]; esp.cmd("off")
    for khz, flip in ((1000, -1), (5000, -1), (10000, -1), (10000, n // 2))[2 if SIM else 0:]:
        while flip >= 0 and spi_frame(51, flip)[1]: flip += 1
        esp.cmd(f"spiopen {khz}"); pico.run("s.open('sniff')"); esp.cmd(f"spirun 51 {n} {3000 if not SIM else 2600} {flip} {300 if not SIM else 0}"); r = pico.one(f"s.heard(51, {n}, {n * 8 + 3000 if not SIM else 60})", "heard"); e = esp.cmd("stat", "job"); esp.cmd("off"); c = pico.one("s.close()", "closed")
        shown = n - r["hidden"]; good = r["heard"] == shown - (flip >= 0) and r["n_wrong"] == (flip >= 0) and (flip < 0 or r["wrong"] == [flip]) and not r["missed"] and not r["left"]
        ok &= want(good and e["done"] and e["frames"] == n and e["hidden"] == r["hidden"], f"SCK {khz // 1000} MHz" + (f", the control, one bit changed in frame {flip}: noticed in {r['wrong']}" if flip >= 0 else "") + f": {r['heard']} of {shown} frames heard right, {r['bytes']} bytes; {r['hidden']} with /CS high, none taken")
        ok &= want(not e["id_bad"] and not e["err"] and e["id"][2:] != "0000", f"  the flash answers {e['id']} each time") & want(not c["fault"] and not c["tripwires"], "  no fault, tripwires clear")
    esp.cmd("spiopen 10000"); pico.run("s.open('sniff')"); esp.cmd(f"spiprog 52 {AT} {3000 if not SIM else 1600} {300 if not SIM else 0}"); r = pico.one(f"s.heard_program(52, {AT}, {8000 if not SIM else 400})", "program"); e = esp.cmd("stat", "job"); k = esp.cmd(f"spicheck 52 {AT} {Z}", "check"); esp.cmd("off"); pico.run("s.close()")
    return ok & want(e["done"] and not k["wrong"], f"the ESP32 erased and wrote {Z} bytes, {k['wrong']} read back wrong") & want(r["program"] == r["bytes"] == Z and r["erased"], f"  the chip heard the erase and {r['program']} of the {Z} bytes")


Z = N["size"]; AT = 0x3F0000                                                      # the flash's last 64 KB


def flash_ok(p, n, what):
    ok = want(p["flash"][:2] in ("ef",) and p["flash"][4:] == "16" or SIM, f"the flash is {p['flash']}: Winbond (ef), 32 Mbit (16)")
    return ok & want(not (p["n_refused"] or p["pages_read_wrong"] or p["bad"] or p["apart"]), f"{what}: {n} times {Z} bytes erased, written and read back, {p['commands']} commands; {p['n_refused']} refused, {p['pages_read_wrong']} pages read wrong")


def s_flash():
    """spi_flash.asm on a real W25Q32: what it writes, the ESP32 reads; what the ESP32 writes, it reads"""
    esp.cmd("off"); pico.run("s.open('flash')"); p = pico.one(f"s.flash({AT}, 61, {min(2, N['sectors'])}, size={Z})", "flash"); c = pico.one("s.close()", "closed"); ok = flash_ok(p, p["sectors"], "the chip"); wrong = []
    esp.cmd("spiopen 5000")
    for s in range(p["sectors"]): k = esp.cmd(f"spicheck {61 + s} {AT + 4096 * s} {Z}", "check"); wrong.append(k["wrong"])
    ok &= want(k["id"] == p["flash"] and not any(wrong), f"the ESP32 reads the same identification, {k['id']}, and the chip's bytes with {wrong} wrong"); esp.cmd(f"spiprog 62 {AT + 0x8000} {3000 if not SIM else 100} 0")
    end = time.time() + 60
    while not esp.cmd("stat", "job")["done"] and time.time() < end: esp.wait(0.5 if not SIM else 0.005)
    esp.cmd("off"); pico.run("s.open('flash')"); r = pico.one(f"s.read({AT + 0x8000}, 62, {Z})", "read"); d = pico.one("s.close()", "closed")
    return ok & want(r["wrong_words"] == 0, f"the chip reads the ESP32's {Z} bytes with {r['wrong_words']} words wrong") & want(not any((c["fault"], c["tripwires"], d["fault"], d["tripwires"])), "no fault, tripwires clear")


def s_flashpair():
    """The same, the copy that drives stopped once in every erase, page write and read; then the same stops with the understudy switched off"""
    esp.cmd("off"); pico.run("s.open('flash', True)"); p = pico.one(f"s.flash({AT}, 71, {N['sectors']}, True, size={Z})", "flash"); c = pico.one("s.close()", "closed"); ok = flash_ok(p, p["sectors"], f"{p['stops']} takeovers, {p['in_transfer']} of them inside a transfer, {p['while_clocking']} while its clock ran"); esp.cmd("spiopen 5000")
    ks = [esp.cmd(f"spicheck {71 + s} {AT + 4096 * s} {Z}", "check")["wrong"] for s in range(p["sectors"])]; ok &= want(not any(ks) and not c["fault"] and not c["tripwires"], f"the ESP32 reads {Z * len(ks)} bytes, {sum(ks)} wrong; no fault, tripwires clear")
    ok &= want(SIM or p["in_transfer"] >= p["stops"] // 3, "a third of the stops or more fell inside a transfer"); esp.cmd("off"); pico.run("s.open('flash')"); pico.run(f"s.flash_alone({AT + 0x9000}, 81, size={Z})"); pico.run("s.close()"); esp.cmd("spiopen 5000"); k = esp.cmd(f"spicheck 81 {AT + 0x9000} {Z}", "check"); esp.cmd("off")
    return ok & want(k["wrong_pages"] == Z // 256, f"to compare, the understudy switched off: each stop broke its page, {k['wrong_pages']} of {Z // 256}")


EE = 32768; OWN = 24576                                                             # the ESP32 writes the last 8 KB of an AT24C256


def ee_there():
    """An address jumper in the other place shows here, and a write protection in the first check"""
    f = esp.cmd("eefind", "found")["found"]
    return want(80 in f, f"I2C addresses that answer: {', '.join('0x%02x' % a for a in f) or 'none'}" + ("" if 80 in f else ". The memory must be 0x50: A0, A1 and A2 to GND, VCC 3.3 V, SCL and SDA the right way round"))


def s_eeprom():
    """An AT24C256: i2c_burst fills it, the ESP32 reads all of it back and writes the last quarter, and i2c_ctrl reads every byte"""
    if not ee_there(): return False
    esp.cmd("off"); pages = N["eepages"]; own = OWN if not SIM else 64 * pages; more = 8192 if not SIM else 64
    pico.run("s.open('eewrite')"); w = pico.one(f"s.ee_write(0, 91, {pages})", "wrote"); c = pico.one("s.close()", "closed")
    ok = want(not w["n_refused"] and w["busy_seen"], f"the chip wrote {w['wrote']} bytes in {w['transfers']} transfers, {w['n_refused']} refused; it saw the memory busy {w['busy_seen']} times")
    want(esp.cmd("eeopen 400")["ok"], "the ESP32 opens it at 400 kHz"); k = esp.cmd(f"eecheck 91 0 {w['wrote']}", "check"); ok &= want(not k["wrong"] and not k["err"], f"the ESP32 reads {k['bytes']} bytes, {k['wrong']} wrong" + (". All of them wrong: is WP on?" if k["wrong"] > k["bytes"] // 2 else ""))
    p = esp.cmd(f"eeprog 92 {own} {more}", "prog"); ok &= want(not p["err"], f"the ESP32 writes {p['bytes']} bytes, the longest write {p['longest_write_us']} us"); esp.cmd("off")
    pico.run("s.open('eeread')"); r = pico.one(f"s.ee_read({((0, own, 91), (own, more, 92)) if not SIM else ((60, 8, 91), (own, 6, 92))})", "wrong"); d = pico.one("s.close()", "closed")
    ok &= want(not r["wrong"] and not r["refused"], f"the chip reads {r['bytes']} bytes, each by a random read of its own, {r['wrong']} wrong, {r['refused']} refused")
    return ok & want(not any((c["fault"], c["tripwires"], d["fault"], d["tripwires"])), "no fault, tripwires clear")


def s_eepair():
    """The driving copy stopped once in every write and in every read; then the same stops in the writes with the understudy switched off"""
    if not ee_there(): return False
    esp.cmd("off"); n = N["eestops"]; pico.run("s.open('eewrite', True)"); w = pico.one(f"s.ee_write(0, 93, {n}, True)", "wrote"); c = pico.one("s.close()", "closed")
    ok = want(w["stops"] == 2 * n and not w["bad"] and not w["n_refused"] and not w["apart"], f"writing: {w['stops']} takeovers, {w['in_transfer']} inside a transfer, {w['in_byte']} of them inside a byte; {w['n_refused']} transfers refused")
    esp.cmd("eeopen 400"); k = esp.cmd(f"eecheck 93 0 {64 * n}", "check"); ok &= want(not k["wrong"] and not k["err"], f"the ESP32 reads {k['bytes']} bytes, {k['wrong']} wrong"); esp.cmd("off")
    pico.run("s.open('eeread', True)"); r = pico.one(f"s.ee_stops({N['eereads']}, 0, {64 * n}, 93)", "reads"); d = pico.one("s.close()", "closed")
    ok &= want(not r["wrong"] and not r["bad"] and not r["apart"], f"reading: {r['stops']} takeovers, {r['in_transfer']} inside a transfer, {r['in_byte']} of them inside a byte; {r['wrong']} bytes wrong")
    ok &= want(SIM or (w["in_transfer"] + r["in_transfer"]) * 2 >= w["stops"] + r["stops"], "half of the stops or more fell inside a transfer") & want(not any((c["fault"], c["tripwires"], d["fault"], d["tripwires"])), "no fault, tripwires clear")
    m = N["eealone"]; at = 8192 if not SIM else 64 * n; pico.run("s.open('eewrite')"); pico.run(f"s.ee_alone({at}, 94, {m})"); pico.run("s.close()"); esp.cmd("eeopen 400"); k = esp.cmd(f"eecheck 94 {at} {64 * m}", "check"); esp.cmd("off")
    return ok & want(k["wrong_pages"] == m, f"to compare, the understudy switched off: each stop broke its page, {k['wrong_pages']} of {m}")


def s_eekeep():
    """After its power has been off: what s_eeprom left and s_eepair does not touch"""
    if not ee_there(): return False
    esp.cmd("off"); parts = ((9216, OWN - 9216, 91), (OWN, EE - OWN, 92)) if not SIM else ((0, 8, 91),); esp.cmd("eeopen 400"); ks = [esp.cmd(f"eecheck {s} {x} {y}", "check") for x, y, s in parts]; esp.cmd("off")
    ok = want(not any(k["wrong"] or k["err"] for k in ks), f"the ESP32 reads {sum(k['bytes'] for k in ks)} bytes, {sum(k['wrong'] for k in ks)} wrong"); pico.run("s.open('eeread')"); r = pico.one(f"s.ee_read({parts})", "wrong"); pico.run("s.close()")
    return ok & want(not r["wrong"] and not r["refused"], f"the chip reads {r['bytes']} bytes, {r['wrong']} wrong")


class Window:
    """A window on this laptop that takes one line, kept in front, and Windows' own count of devices that come and go meanwhile"""
    TITLE = "escapement keyboard"

    def __init__(self, seconds):
        import ctypes, tempfile
        self.file = Path(tempfile.gettempdir()) / "escapement-usb-typed.txt"; self.file.unlink(missing_ok=True); self.u = ctypes.WinDLL("user32"); self.u.FindWindowW.argtypes = (ctypes.c_wchar_p,) * 2; self.u.FindWindowW.restype = self.u.GetForegroundWindow.restype = ctypes.c_void_p; self.u.SetForegroundWindow.argtypes = (ctypes.c_void_p,)
        ps = ["powershell", "-NoProfile", "-Command"]; self.ev = subprocess.Popen(ps + [f"Register-CimIndicationEvent -ClassName Win32_DeviceChangeEvent -SourceIdentifier dev | Out-Null; Start-Sleep {seconds}; @(Get-Event -SourceIdentifier dev -ErrorAction SilentlyContinue | ForEach-Object {{ '' + $_.SourceEventArgs.NewEvent.EventType + '@' + [int64]($_.TimeGenerated.Ticks / 10000) }}) -join ' '"], stdout=subprocess.PIPE, text=True)
        self.p = subprocess.Popen(ps + [f"$Host.UI.RawUI.WindowTitle = '{self.TITLE}'; $l = Read-Host 'the chip types here'; Set-Content -Encoding ascii -Path '{self.file}' -Value $l"], creationflags=subprocess.CREATE_NEW_CONSOLE)
        self.on = True; self.front = self.lost = 0; threading.Thread(target=self.hold, daemon=True).start(); end = time.time() + 15
        while not self.front and time.time() < end: time.sleep(0.1)
        if not self.front: raise OSError("the window does not come to the front")

    def hold(self):
        while self.on:
            h = self.u.FindWindowW(None, self.TITLE)
            if h and self.u.GetForegroundWindow() == h: self.front = 1
            elif h: self.lost += self.front; self.u.keybd_event(0x12, 0, 0, 0); self.u.keybd_event(0x12, 0, 2, 0); self.u.SetForegroundWindow(h)
            time.sleep(0.1)

    def line(self):
        end = time.time() + 5
        while not self.file.exists() and time.time() < end: time.sleep(0.2)
        time.sleep(0.3); return self.file.read_text(encoding="ascii", errors="replace").strip() if self.file.exists() else None

    def close(self):
        self.on = False
        if self.p.poll() is None: subprocess.run(["taskkill", "/F", "/T", "/PID", str(self.p.pid)], capture_output=True)

    def events(self):
        """Arrivals and removals as moments: one keyboard is three devices to Windows (USB, HID, keyboard), so three events at once are one arrival"""
        t = sorted((int(b), a) for a, b in (x.split("@") for x in self.ev.communicate(timeout=120)[0].split())); out = []
        for kind in "23":
            groups = []
            for ms, a in t:
                if a == kind and groups and ms - groups[-1][0] < 1000: groups[-1].append(ms)
                elif a == kind: groups.append([ms])
            out.append([len(g) for g in groups])
        return out


def s_usboled():
    """One image: usb_hid types a line on this laptop and i2c_burst draws it on the SSD1306, each with an understudy, so all four contexts work. For every
    character the copy that drives the display is stopped inside a transfer and the one that drives the keyboard while the laptop polls it. Leave the keyboard alone meanwhile"""
    esp.cmd("off"); ok = True
    for name, line, seed in ((("usboled", N["line"], 3),) if SIM else (("usboled1", "escapement\n", 5), ("usboled", f"escapement {time.time_ns() // 1000 % 1000000:06d}\n", 4), ("usboled", N["line"], 3))):
        w = Window(28) if not SIM else None; alone = name == "usboled1"
        try:
            pico.run(f"s.usb_open('{name}'{', attach=None' if SIM else ''})"); time.sleep(6 if not SIM else 0); p = pico.one(f"s.type({line!r}, {seed}{', 1, 1' if SIM else ''}{', alone_after=5' if alone else ''})", "stopped_at" if alone else "typed")
            if alone: time.sleep(1); pico.run("s.usb_close()"); w.u.keybd_event(0x0D, 0, 0, 0); w.u.keybd_event(0x0D, 0, 2, 0)
            got = w.line() if w else esp.typed(line); c = {} if alone else pico.one("s.usb_close()", "closed")
        finally:
            if w: w.close()
        if alone: ok &= want(got is not None and "escapement".startswith(got) and len(got) <= 6 and p["display_whole"] == 0, f"to compare, the understudies switched off: both stop at character 5, the laptop has {got!r} and the display's transfer is cut off"); continue
        n = len(line) - 1; ok &= want(got == line.strip(), f"the laptop received {got!r}" + ("" if got == line.strip() else f", not {line.strip()!r}"))
        ok &= want(p["right"] == p["shown"] == n, f"the display's {p['shown']} pictures, as recorded on its wires: {p['right']} right, byte for byte, with a takeover in each"); ok &= want(p["in_transfer"] >= n - 1 and not p["bad"], f"{p['display']} takeovers of the display, {p['in_transfer']} inside a transfer, {p['in_byte']} inside a byte; {p['keyboard']} of the keyboard")
        ok &= want(p["ctx"] == 0x55 and not p["host_error"] and not c["fault"] and not c["tripwires"], "all four contexts still run; no fault, tripwires clear")
        if w: a, r = w.events(); ok &= want((a, r) == ([3], [3]), f"Windows saw the keyboard arrive {len(a)} and leave {len(r)} time, as {a} and {r} devices")
        elif SIM: ok &= want(not esp.errors(), f"the USB host model: {esp.errors()[:3]}")
    return ok


STEPS = [("wiring", s_wiring), ("i2c400", s_i2c400), ("i2c100", s_i2c100), ("update", s_update), ("repair", s_repair), ("cuts", s_cuts), ("i2calone", s_i2calone), ("uart", s_uart), ("ir", s_ir), ("can", s_can), ("canpair", s_canpair), ("canrx", s_canrx), ("canshare", s_canshare)]
if SIM: STEPS.pop()                                              # (canshare needs three real nodes; sw/tests/test_can_lu.py has the bus in simulation)
LATER = [("usboled", s_usboled), ("monitor", s_monitor), ("sniff", s_sniff), ("flash", s_flash), ("flashpair", s_flashpair), ("eeprom", s_eeprom), ("eepair", s_eepair), ("eekeep", s_eekeep)]; MORE = {n for n, _ in LATER}   # (a wiring of their own)
ALONE = [("four", s_four), ("tally", s_tally), ("soak", s_soak)]                                                             # only when asked for


def side(argv):
    """The Pico's module and class for these arguments: it has little memory, so only what the steps need"""
    asked = {a for a in argv if not a.startswith("-")} or {n for n, _ in STEPS}
    assert not asked & {"four", "tally"} or asked <= {"four", "tally"}, "four and tally have a module of their own on the Pico: run them apart"
    return ("espmore", "More") if asked & MORE else ("espfour", "Four") if asked & {"four", "tally"} else ("esprepair", "Repair") if asked & {"repair", "cuts", "soak"} else ("espside", "Side")


NEED = {"monitor": (21, 22), "ee": (21, 22), "sniff": (18, 23, 19, 5), "flash": (18, 23, 19, 5), "i2c": (21, 22), "update": (21, 22), "repair": (21, 22, 16, 17), "cuts": (21, 22, 16, 17), "soak": (21, 22, 16, 17), "four": (16, 17), "tally": (16, 17), "uart": (16, 17), "ir": (16, 17), "can": (25,)}


def ports():
    from serial.tools import list_ports
    p = [x.device for x in list_ports.comports() if x.vid == 0x2E8A and x.pid == 5]; e = [x.device for x in list_ports.comports() if x.vid in (0x10C4, 0x1A86)]
    p, e = os.environ.get("ESC_PICO") or p, os.environ.get("ESC_ESP32") or e
    if not isinstance(p, str):
        if len(p) != 1: raise SystemExit(f"MicroPython Picos found: {p}. Plug in the Pico W, or set ESC_PICO=COMx")
        p = p[0]
    if not isinstance(e, str):
        if len(e) != 1: raise SystemExit(f"ESP32 boards found: {e}. Plug it in, or set ESC_ESP32=COMx")
        e = e[0]
    return p, e


if __name__ == "__main__":
    if "--list" in sys.argv: print(*(n for n, _ in STEPS + LATER + ALONE)); sys.exit()
    todo = [a for a in sys.argv[1:] if not a.startswith("-")] or [n for n, _ in STEPS]; assert set(todo) <= {n for n, _ in STEPS + LATER + ALONE}, todo; assert not MORE & set(todo) or set(todo) <= MORE, "these need another wiring: run them apart"
    D = OUT / ("logs-sim" if SIM else "logs"); D.mkdir(parents=True, exist_ok=True); log = (D / ("start.txt" if not SIM else f"start-{todo[0]}.txt")).open("a", encoding="utf-8", newline="\n")
    say(f"== {datetime.datetime.now():%F %T}  run.py {hashlib.sha256(Path(__file__).read_bytes()).hexdigest()[:12]}, {' '.join(todo)}, {'simulated' if SIM else 'bench'}, CAN by {WAY}")
    if SIM: import sim; pico, esp = sim.boards(keep, say)
    else: a, b = ports(); esp = Esp(b); pico = Pico(a)
    bad = []; checked = set()
    for name, f in STEPS + LATER + ALONE:
        if name not in todo: continue
        STEP = name; log = (D / f"{name}.txt").open("a", encoding="utf-8", newline="\n"); t = time.time(); say(f"== {name}, {datetime.datetime.now():%F %T}"); why = ""
        try:
            pins = next((v for k, v in NEED.items() if name.startswith(k)), ()); ok = name == "wiring" or "wiring" in checked or set(pins) <= checked
            if not ok: ok = s_wiring(pins); checked |= set(pins) if ok else set()
            if ok: ok = f()
            else: why = "  (its wires)"
        except Exception as x:
            say(f"{type(x).__name__}: {x}"); ok = False; why = f"  {type(x).__name__}"
            if SIM: import traceback; traceback.print_exc()
        if name == "wiring" and ok: checked.add("wiring")
        line = f"{datetime.datetime.now():%H:%M}  {name:9s} {'PASS' if ok else 'FAIL'}  {time.time() - t:.0f} s{why}"; say(line)
        with (OUT / ("summary-sim.txt" if SIM else "summary.txt")).open("a", encoding="utf-8", newline="\n") as s: s.write(line + "\n")
        if not ok:
            bad.append(name)
            if name == "wiring": print("stopped: fix this first"); break
    try: esp.cmd("off"); pico.run("s.rest()")
    except Exception as x: say(f"at the end: {x}")
    print("\nALL PASS" if not bad else f"\nFAILED: {bad}"); sys.exit(bool(bad))
