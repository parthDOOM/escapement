"""run.py: the ESP32 bench (README.md has the wires).

    python run.py                    every step in order; stops if the wiring check fails
    python run.py i2c400 uart        only these steps (each checks the wiring it needs first)
    python run.py --list
    python run.py --sim [steps]      the same steps, short, on the simulated board and a simulated ESP32

Everything goes to build/: logs/<step>.txt, a line a step in summary.txt, and every row in rows.jsonl. ESC_PICO and ESC_ESP32 name the ports (COMx)
where they are not found by themselves."""
import datetime, hashlib, json, os, queue, subprocess, sys, threading, time
from pathlib import Path
H = Path(__file__).resolve().parent; OUT = H / "build"; sys.dont_write_bytecode = True; sys.path.insert(0, str(H))
from espdata import frame
SIM = "--sim" in sys.argv
FULL = dict(stops=1000, slow=300, updates=500, controls=40, lib=400, stream=60000, frames=10000, canstops=1000, canlu=1000, canrx=3000, share=2000, ir=40, back=30)
SHORT = dict(stops=4, slow=2, updates=5, controls=3, lib=4, stream=120, frames=6, canstops=12, canlu=12, canrx=5, share=6, ir=1, back=1)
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
        r = self.cmd("id", "id"); assert "escbench" in r["id"], r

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
        while time.time() < end:
            for r in self.drain(0.05):
                if want in r: return r
                self.also.append(r)
        raise OSError(f"no answer from the ESP32 to {line!r}")

    def wait(self, s): self.drain(s)


class Pico:
    def __init__(self, port):
        from mpremote.transport_serial import SerialTransport
        self.t = SerialTransport(port, 115200); self.t.enter_raw_repl(soft_reset=True); self.run("import sys, json; sys.path.insert(0, '/pb'); import espside; s = espside.Side()")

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
if WAY == "xcvr": WIRES = {k: v for k, v in WIRES.items() if k != 25}  # (a transceiver sits between)


def s_wiring(only=None):
    """The chip in reset; the ESP32 pulls one line low at a time, and only that one may fall at the Pico. Then the pull-ups."""
    pico.run("s.rest()"); esp.cmd("off"); ok = True
    for p, u in WIRES.items():
        if only and p not in only: continue
        esp.cmd(f"low {p}"); v = pico.one("s.say(uio=s.levels(True))", "uio")["uio"]
        low = [k for k in range(8) if not v >> k & 1 and k in WIRES.values()]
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
    e = esp.cmd("off"); rs = esp.also; return next(r for r in rs if "ops" in r), next(r for r in rs if "memory" in r)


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


STEPS = [("wiring", s_wiring), ("i2c400", s_i2c400), ("i2c100", s_i2c100), ("update", s_update), ("i2calone", s_i2calone), ("uart", s_uart), ("ir", s_ir), ("can", s_can), ("canpair", s_canpair), ("canrx", s_canrx), ("canshare", s_canshare)]
if SIM: STEPS.pop()                                              # (canshare needs three real nodes; sw/tests/test_can_lu.py has the bus in simulation)
NEED = {"i2c": (21, 22), "update": (21, 22), "uart": (16, 17), "ir": (16, 17), "can": (25,)}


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
    if "--list" in sys.argv: print(*(n for n, _ in STEPS)); sys.exit()
    todo = [a for a in sys.argv[1:] if not a.startswith("-")] or [n for n, _ in STEPS]; assert set(todo) <= {n for n, _ in STEPS}, todo
    D = OUT / ("logs-sim" if SIM else "logs"); D.mkdir(parents=True, exist_ok=True); log = (D / ("start.txt" if not SIM else f"start-{todo[0]}.txt")).open("a", encoding="utf-8", newline="\n")
    say(f"== {datetime.datetime.now():%F %T}  run.py {hashlib.sha256(Path(__file__).read_bytes()).hexdigest()[:12]}, {' '.join(todo)}, {'simulated' if SIM else 'bench'}, CAN by {WAY}")
    if SIM: import sim; pico, esp = sim.boards(keep, say)
    else: a, b = ports(); esp = Esp(b); pico = Pico(a)
    bad = []; checked = set()
    for name, f in STEPS:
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
