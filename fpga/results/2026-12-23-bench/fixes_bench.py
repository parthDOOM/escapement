"""The four RTL faults fixed in version 3.4.2 (D-86 to D-89), shown on the pins of the FPGA bench.

    python fixes_bench.py --port COM8 --expect new     (chip.fs of 3.4.2 loaded: every case must pass)
    python fixes_bench.py --port COM8 --expect old     (chip.fs of 3.4.1 loaded: the control, every
                                                        case must show the fault)
    python fixes_bench.py --mock new|old               (the simulated board, no hardware)

No wiring beyond the bring-up's 32 jumpers. The host commands come from this laptop, frame by
frame, through the Pico's bringup.Link (as loadchecked_bench.py). Cases:

  cancelled SEND (D-86)      a SEND, an OFF, a second SEND: on 3.4.1 the second packet starts at the
                             first one's deadline. Judged by the execution digest at the halt, which the
                             simulator gives for both versions.
  restart and pins (D-87)    a program leaves pin 0 driven low and halts; the halted context gets a new
                             program that drives nothing and is restarted, with no CTX_STOP between. The
                             pin must be released (the Pico's pull-up reads high).
  restart and line unit      context 0 uses the line unit and is reloaded without it, then context 1 is
                             reloaded with a program that uses it: no ADMIT/OWNER fault.
  restart and capture        a capture for ever, a reload with a program that fills the tape, edges on
                             pin 1: the tape must hold only the new program's words.
  a long pause (D-88, D-89)  four contexts wait for the host 50 s at 50 MHz (2.5e9 ticks, past 2^31):
                             WAITT on a passed timer, ADDT 0xFFFFFF then WAITT, an EXPECT after an old
                             window, and an EMIT at the passed timer, which must fault ADMIT/PAST.
  the same with 1 s          the control inside the run: both versions must behave alike.
"""

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
NEW = HERE.parents[1] / "wt-fixes"          # version 3.4.2
OLD = HERE.parents[1] / "wt-review"         # b94f1a4, version 3.4.1's RTL and simulator
M32 = 0xFFFFFFFF

CANCEL = """.tape 0xF0, 0x00140800, 0x00800010, 0
.tape 0x10, 0x55, 0x0F
.own 0, 0
.own 1, 0
.entry 0, main
main: MOVI r0, 0xF0
   MOVHI r0, 0x3000
   LINE r0
   MOVI r1, 0x0810
   MOVI r2, 0x0811
   RDTIME r3
   SETT r3
   MOVI r3, 0
   ADDT 100
   SEND r1
{wait}   LINE r3
   LINE r0
   ADDT 40
   NOP
   NOP
   ADDT 300
   SEND r2
   ADDT 0xFFFF
   GETL r1
   HALT
"""
DRIVES = ".entry 0, main\n.own 0, 0\nmain: ADDT 40\n EMIT 1, 0, 1\n HALT\n"
NOTHING = ".entry 0, main\n.own 0, 0\nmain: NOP\n HALT\n"
CAPTURES = """.entry 0, main
.own 0, 0
main: MOVI r0, 0
   MOVHI r0, 0x8102                    ; pin 1's edges into the whole tape, for ever
   CAPT r0
   HALT
"""
FILLS = """.entry 0, main
.own 0, 0
main: MOVI r0, 0
   MOVI r1, 0x1234
   LDLC 256
fill: STT r1, r0, 0
   ADDI r0, 1
   DJNZ fill
   PUSH r1
   HALT
"""
PAUSE = {
    0: "m: ADDT 20\n WAITT\n POP r0\n WAITT\n PUSH r0\n HALT\n",
    1: "m: ADDT 20\n EXPECT 2, 0, ARRIVE, 9\n POP r1\n RDTIME r0\n SETT r0\n ADDT 40\n"
       " EXPECT 2, 0, ARRIVE, 9\n ADDT 10\n WAITT\n PUSH r1\n HALT\n",
    2: "m: ADDT 20\n WAITT\n POP r0\n ADDT 0xFFFFFF\n WAITT\n PUSH r0\n HALT\n",
    3: "m: ADDT 20\n POP r0\n EMIT 8, 8, 8\n HALT\n",
}


def pause_image(assemble, paged):
    return paged({k: assemble(f".entry {k}, m\n" + (f".own 3, {k}\n" if k == 3 else "") + body) for k, body in PAUSE.items()})


def line_images(assemble, paged):
    def ctx(k, uses):
        tape = "".join(f".tape {0xF0 + 8 * j}, 0x{0x140800 | 9 * j:x}, 0x00800010, 0\n" for j in (0, 1))
        body = (f" MOVI r0, {0xF0 + 8 * k}\n MOVHI r0, 0x3000\n LINE r0\n ADDT 0xFFFFFF\n GETL r1\n" if uses else " NOP\n")
        return assemble(f".entry {k}, m\n.own {k}, {k}\n{tape}m:\n{body} HALT\n")
    return [paged({0: ctx(0, a), 1: ctx(1, b)}) for a, b in ((1, 0), (0, 0), (0, 1))]


# ------------------------------------------------------------------ the two boards
class PicoBoard:
    SETUP = ("import sys, gc, os\nos.chdir('/')\nimport bringup\ngc.collect()\nimport barepico\ngc.collect()\n"
             "io = barepico.open_io(sys_hz=100000000)\nio.select()\nio.uio_pullups()\n")

    def __init__(self, port):
        from mpremote.transport_serial import SerialTransport
        self.t = SerialTransport(port, baudrate=115200)
        self.t.enter_raw_repl()
        self.ex(self.SETUP)

    def ex(self, code):
        return self.t.exec(code).decode().strip()

    def fresh(self, hz):
        self.ex(f"io.set_clock({hz}); io.reset(True); io.sleep_ms(2); io.reset(False); io.sleep_ms(2); L = bringup.Link(io, fast=True)")

    def xfer(self, frame):
        return bytes.fromhex(self.ex("print(L.xfer(bytes.fromhex('%s')).hex())" % bytes(frame).hex()))

    def uio(self):
        return int(self.ex("print(io.read_uio())"))

    def wiggle(self, n):
        self.ex(f"for i in range({n}):\n io.uio_drive(2, (i & 1) << 1)\nio.uio_drive(0, 0)")

    def sleep(self, s):
        time.sleep(s)

    def close(self):
        self.t.exit_raw_repl()
        self.t.close()


class MockedBoard:
    def __init__(self, tree):
        sys.path[:0] = [str(tree / "sw"), str(tree / "sw" / "rp2350"), str(tree / "sw" / "tests")]
        import bringup
        import demoboard_mock as D
        self.D, self.bringup = D, bringup

    def fresh(self, hz):
        self.b = self.D.MockBoard(self.D.SimChip(), clock_hz=hz)
        self.io = self.b.io(self.bringup)
        self.io.select()
        self.io.uio_pullups()
        self.io.set_clock(hz)
        self.L = self.bringup.Link(self.io, fast=True)
        self.hz, self.page = hz, 0
        from eschost import protocol
        self.P = protocol

    def xfer(self, frame):
        """The simulated chip knows no command sent for a live reload: those act on the core here."""
        chip = self.b.chip
        if frame[0] == self.P.IMEM_PAGE:
            self.page = frame[1]
        if chip.running and frame[0] in (self.P.CTX_STOP, self.P.CTX_START, self.P.WRITE_IMEM, self.P.IMEM_PAGE):
            m = chip.m
            if frame[0] == self.P.CTX_STOP:
                m.host_ctx_stop(frame[1])
            elif frame[0] == self.P.CTX_START:
                m.host_ctx_start(frame[1])
            elif frame[0] == self.P.WRITE_IMEM:
                for i in range(2, len(frame) - 3, 4):
                    m.imem_write(self.page << 8 | frame[1] + (i - 2) // 4, int.from_bytes(frame[i:i + 4], "big"), self.page)
            m.run(16, stop_when_idle=False)       # (the simulated board skips time while all are halted)
            return bytes(len(frame))
        return self.L.xfer(frame)

    def uio(self):
        return self.io.read_uio()

    def wiggle(self, n):
        for i in range(n):
            self.io.uio_drive(2, (i & 1) << 1)
            self.io.sleep_us(40)
        self.io.uio_drive(0, 0)

    def sleep(self, s):
        if s < 0.02:
            return self.io.sleep_us(int(s * 1e6))
        m, left = self.b.chip.m, int(s * self.hz) & ~3
        while left:                                  # waiting contexts see time pass in steps
            step = min(left, 1 << 27)
            m.now = (m.now + step) & M32
            for x in m.ctx:
                for f in x.inflight:
                    f.commit_tick += step
            left -= step
            self.io.sleep_us(20)

    def close(self):
        pass


# ------------------------------------------------------------------ the cases
def cases(board, tools, digests):
    assemble, paged, P = tools
    host = P.Host(board.xfer)

    def words_of(image, page=0):
        w = image.words[256 * page:256 * page + 256]
        n = max((i for i, x in enumerate(w) if x), default=0) + 1
        return list(w[:n])

    def begin(image, hz=25_000_000):
        board.fresh(hz)
        host.load(image)
        host.clear_err()
        host.start()

    def states():
        s = host.status()["ctx_state"]
        return [s >> 2 * k & 3 for k in range(4)]       # 1 running, 2 halted, 3 faulted

    out = []

    def add(name, new, old, seen):
        out.append({"case": name, "new": bool(new), "old": bool(old), "seen": seen})
        print(f"  {name}: {seen}", flush=True)

    for wait in (0, 8, 20):
        begin(assemble(CANCEL.format(wait="   NOP\n" * wait)))
        board.sleep(0.01)
        d, st = host.read_dbg(0, 16), states()[0]
        host.stop()
        add(f"cancelled SEND, {wait} NOPs before the OFF", d == digests["new"][str(wait)] and st == 2,
            d == digests["old"][str(wait)], f"digest 0x{d:08x}, state {st}")

    begin(assemble(DRIVES))
    board.sleep(0.005)
    before = board.uio() & 1
    host.imem_page(0)                                   # restarted without a CTX_STOP, which releases them itself
    host.write_imem(0, words_of(assemble(NOTHING)))
    host.ctx_start(1)
    board.sleep(0.005)
    after, ff = board.uio() & 1, host.read_dbg(0, 14)
    host.stop()
    add("restart and pins", (before, after, ff) == (0, 1, 0), (before, after) == (0, 0), f"pin 0 reads {before}, after the restart {after}, fault word 0x{ff:x}")

    images = line_images(assemble, paged)
    begin(images[0])
    board.sleep(0.005)
    for k in (0, 1):
        host.reload(k, [(256 * k, words_of(images[k + 1], k))], paged=True)
        board.sleep(0.005)
    ff, st = host.read_dbg(0, 14), states()
    host.stop()
    add("restart and line unit", ff == 0 and st[:2] == [2, 2], ff != 0 and st[1] == 3, f"fault word 0x{ff:x}, states {st[:2]}")

    begin(assemble(CAPTURES))
    board.sleep(0.002)
    board.wiggle(8)
    host.reload(0, [(0, words_of(assemble(FILLS)))])
    board.sleep(0.005)
    filled = host.mbx_pop(0)
    board.wiggle(64)
    host.stop()
    tape = host.read_tape(0, 256)
    bad = sum(w != 0x1234 for w in tape)
    add("restart and capture", bad == 0, bad > 0, f"program said {filled}, {bad} of 256 tape words are not its own")

    img = pause_image(assemble, paged)
    for secs in (1, 50):
        begin(img, 50_000_000)
        board.sleep(0.005)
        board.sleep(secs)
        for k in range(4):
            host.mbx_push(k, 0x700 + k)
        board.sleep(0.01)
        st, ff = states(), host.read_dbg(0, 14)
        got = [host.mbx_pop(k) for k in range(3)]
        host.stop()
        want = st == [2, 2, 2, 3] and [_word(g) for g in got] == [0x700, 0x701, 0x702]
        add(f"pause of {secs} s at 50 MHz", want, want if secs == 1 else st[:3] == [1, 3, 1] and st[3] != 3,
            f"states {st}, words {[_word(g) for g in got]}, fault word 0x{ff:x}")
    return out


def _word(g):
    while isinstance(g, (list, tuple)):
        g = g[-1]
    if isinstance(g, dict):
        g = g.get("word", g.get("data"))
    return g


def digests_of(tree):
    code = ("import sys, json; sys.dont_write_bytecode = True; sys.path[:0] = [sys.argv[1] + '/sw', sys.argv[2]]\n"
            "from fixes_bench import CANCEL\nfrom escasm import assemble\nfrom esciss import Machine\nr = {}\n"
            "for w in (0, 8, 20):\n m = Machine(assemble(CANCEL.format(wait='   NOP\\n' * w)), board=lambda t, o, oe: (o | ~oe) & 0xFF)\n"
            " m.run(200000)\n assert m.ctx[0].state == 2\n r[w] = m.dbg_read(0, 16)\nprint(json.dumps(r))")
    return json.loads(subprocess.run([sys.executable, "-c", code, str(tree), str(HERE)], capture_output=True, text=True, check=True).stdout)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="COM8")
    ap.add_argument("--expect", choices=("new", "old"))
    ap.add_argument("--mock", choices=("new", "old"))
    ap.add_argument("--out")
    a = ap.parse_args()
    sys.dont_write_bytecode = True
    want = a.mock or a.expect or "new"
    digests = {"new": digests_of(NEW), "old": digests_of(OLD)}
    # with 20 NOPs the first SEND has retired before the OFF: the control, alike in both versions
    assert [digests["new"][k] != digests["old"][k] for k in ("0", "8", "20")] == [True, True, False], digests
    if a.mock:
        board = MockedBoard(NEW if a.mock == "new" else OLD)
    else:
        sys.path[:0] = [str(NEW / "sw"), str(NEW / "sw" / "rp2350")]
        board = PicoBoard(a.port)
    from escasm import assemble, paged
    from eschost import protocol as P
    print(f"{'simulated board' if a.mock else a.port}, expecting version 3.4.{'2' if want == 'new' else '1'}", flush=True)
    try:
        rows = cases(board, (assemble, paged, P), digests)
    finally:
        board.close()
    ok = all(r[want] for r in rows)
    for r in rows:
        print(f"{'PASS' if r[want] else 'FAIL'}  {r['case']}: as version 3.4.{'2' if want == 'new' else '1'}")
    if a.out:
        Path(a.out).write_text(json.dumps({"expect": want, "pass": ok, "digests": digests, "cases": rows}, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"3.4.2 fixes bench ({want}): {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
