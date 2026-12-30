"""Build bring-up bundles for the Tiny Tapeout demo board (run on a PC).

    python sw/rp2350/make_bundle.py [OUT_DIR] [--trace] [FIRMWARE.asm ...]

One bundle per firmware, by default every firmware/*.asm except the replay template.
Each firmware is assembled and run on the ISS in the demo board's environment: nothing
plugged into the bidirectional Pmod and the RP2xxx pull-ups on uio[7:0], so a pin the
chip does not drive reads 1. That is the ISS default board.

The bundle (JSON) carries the image, the configuration, the tape contents and what the
model predicts the chip will show (`expect`):

  halt    every context halts or faults: the final digest (READ_DBG sel 16), context
          states, registers, first fault, pin levels and leads.
  steady  the program settles into a repeating pattern, typically waiting for a host
          mailbox word or an input edge. Waiting commits keep folding into the digest,
          so the bundle carries the digest at a reference tick t0 and the values folded
          in one period; bringup.py stops the chip and finds its digest on that orbit.
  replay  a firmware in NO_PREDICT, which never settles into a pattern the Pico can hold:
          the bench runs it for REPLAY_TICKS, stops it and records what the chip holds,
          and replay_check.py judges that record against the model on the laptop.
  none    neither halt nor steady within the tick budget (and not in NO_PREDICT): only
          loading, running, the fault state and the leads are checked.

`cert` lists escert's certificate per enabled context, [ctx, status, bound]. Normal
bundles require CHECKED for the assembled image. bringup.py
reads the chip's `min_lead` (READ_DBG sel 9) after the run and fails the firmware if it
is below the bound (null: no event site, nothing to bound).

Variants (VARIANTS) are a firmware assembled with `.equ` overrides under their own
name; `logic_analyzer_stream` is the streaming capture escapement_demo.stream() runs.

sw/rp2350/bringup.py (stage 5) and escapement_demo.py read these files. With --trace,
OUT_DIR/<name>.pins.csv lists every change of uio_out/uio_oe in the model run (tick,
out, oe), to compare with a logic analyser capture of the chip.
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "sw"))

from bringup import F_CLK, STEADY_GUARD_US  # noqa: E402
from escasm import assemble, assemble_file  # noqa: E402
from escert import certify  # noqa: E402
from escmodels import Board, UartRx  # noqa: E402
from esciss import Machine  # noqa: E402
from esciss.machine import DG_POLY, M32, RUNNING, default_board, reached  # noqa: E402

SKIP = {"replay.asm",       # a template: sw/esctape fills in its pins and trace
        "westminster.asm"}  # a 16 s tune, far beyond the model budget below
MAX_TICKS = 2_000_000       # model budget per firmware (80 ms of chip time)
# A steady prediction's phases or folds longer than this (JSON bytes) go to <name>.phases (one
# phase a line) and <name>.folds (4 bytes a fold), and bringup.py reads only what it needs:
# the Pico parses a bundle whole, and MicroPython on the RP2040 has under 200 KB of heap
# (XY2-100's 1,204 phases, inline, need more; its 1,204 folds, after 80 bundles on the bench,
# found no 8 KB block left).
PHASES_INLINE = 4096
MAX_PERIOD = 8192           # longest repeating pattern searched for, in ticks
SETTLE = 4                  # ticks a halt prediction waits for a faulted context's pin release
CHUNK = 4096
REPLAY_TICKS = 1_000_000    # a replay bundle's run on the bench (40 ms at 25 MHz); the model
                            # replays it in about 20 s on the laptop
# Firmware with no periodic prediction. The seven-segment animation waits 160 ms between
# frames, so a short repeating wait looks steady until the next frame; the tape-driven
# generated transmitters (WS2812, WS2801) re-anchor on RDTIME every packet, so the digest
# never repeats;
# DShot (frames every 3125 ticks beside a context polling its mailbox: 12,500) and SENT
# (an all-zero frame is 11,775 ticks) repeat over more than MAX_PERIOD; CEC and DALI look
# at the host every millisecond while the bus is idle (25,000 ticks). VGA Pong's lines
# repeat every 800 ticks, but its game changes the picture every frame (420,000 ticks).
# The 10BASE-T transmitters send a link pulse every 16 ms (640,000 ticks at their
# 40 MHz); the S.BUS receiver, on the demo board's pulled-up pins, sees an inverted line
# held at a start bit, and keeps receiving (and counting) bad frames. The Modbus servers
# (modbus_rtu, modbus_full) look at the host every millisecond while the bus is idle (25,020 ticks), and the servo
# driver's frames are 22 ms apart (550,000 ticks). The LIN responder and the 1-Wire
# device look at the host every millisecond while the bus is idle (25,000 ticks, RDTIME each
# time): inside that wait the model sees a 4-tick pattern, and its self-check ends before the
# millisecond is up. PWM audio, with no host on the bench, plays silence and counts every silent
# sample in the tape (UNDER), so its state never repeats. Held-out round: the S/PDIF
# transmitter's channel status repeats every 192 frames (196,608 ticks at CELL 8), past
# MAX_PERIOD; the PS/2 host looks at its mailbox every 100 us while the bus is idle (RDTIME
# each time), and the M-Bus slave every 4 bit times (41,668 ticks at 2400 baud, RDTIME each
# time): the model's check ends at that wait's end, before the bench's link can stop the chip
# (bench 2026-11-25: stopped at tick 91,598, the prediction good to tick 41,679).
# Held-out round 2: the ISO 7816 reader looks at its card line and its mailbox in windows
# of POLL ticks, RDTIME each time; the SSI master clocks its encoder every PERIOD_US, 12,500
# ticks at its default 500 us and 25 MHz, past MAX_PERIOD.
# None of these settles, so the Pico cannot judge them from a bundle it can hold. They are
# bundled with kind "replay": the bench runs each for REPLAY_TICKS, stops it, and records
# its digest, every context's state, PC and registers, the pins and the first fault in
# proof.json; replay_check.py, on the laptop, runs the model to the point where its digest
# equals the chip's (every commit and pin change folds into the digest, so that point is
# where the chip stopped) and compares the whole record there.
NO_PREDICT = {"seven_seg.asm", "ws2812_gen.asm", "ws2801_tx.asm", "dmx512_tx.asm", "dshot_tx.asm",
              "sent_tx.asm", "cec.asm", "dali.asm", "vga_pong.asm", "eth_tx.asm", "udp_tx.asm",
              "sbus_rx.asm", "modbus_rtu.asm", "servo.asm", "lin_resp.asm", "onewire_dev.asm",
              "modbus_full.asm", "pwm_audio.asm", "spdif_tx.asm", "ps2_host.asm",
              "mbus_slave.asm", "iso7816_reader.asm", "ssi_master.asm"}
# Variants: name -> (firmware, .equ overrides): the logic analyser streaming a
# 64-word ring to the host during the run (escapement_demo.stream).
VARIANTS = {"logic_analyzer_stream": ("logic_analyzer.asm",
                                      {"STREAM": 1, "BASE": 0x80, "LIM": 0xC0})}
# Optional demo-board smoke tests (bringup.py stage 6): firmware -> UART it transmits.
SMOKE_UART = {"uart_tx.asm": (0, 115200)}


def fold(d: int, x: int) -> int:
    """One active digest edge (docs/11-SEMANTICS.md §10.1)."""
    return (((d << 1) & M32) ^ (DG_POLY if d >> 31 else 0) ^ x) & M32


class Recorder(Machine):
    """The ISS, recording the value x folded at every active digest edge."""

    def __init__(self, image, board=None, board_b=None):
        self.xs: list[tuple[int, int]] = []        # (tick, x)
        super().__init__(image, board, board_b)

    def _digest_edge(self, out, oe, ob, commit):
        active = (commit is not None or self._ld_dg is not None
                  or (out, oe, (ob ^ 0x1F) & 0x1F) != self._dg_prev)
        d0 = self.dg
        super()._digest_edge(out, oe, ob, commit)
        if active:
            self.xs.append((self.now, self.dg ^ fold(d0, 0)))


def snapshot(m: Machine) -> dict:
    """What the host can read back: per context [state, pc, r0..r3], first fault, pins, and
    each context's min_lead (0xFFFF: it queued no event)."""
    out, oe = m.outputs()
    return {
        "ctx": [[x.state, x.pc] + list(x.r) for x in m.ctx],
        "first_fault": m.dbg_read(0, 14),
        "fault_tick": m.dbg_read(0, 15),
        "uio": default_board(m.now, out, oe),
        "uio_out": out, "uio_oe": oe,
        "min_lead": [m.dbg_read(k, 9) >> 16 for k in range(4)],
    }


def _arch(m: Machine) -> tuple:
    """Architectural state that must repeat in a steady pattern (time registers excluded)."""
    return (tuple((x.state, x.pc, tuple(x.r), x.sh, x.lc, x.z, x.c, len(x.fifo),
                   x.irq_pending) for x in m.ctx), m.outputs(), m.ff.valid)


def _halted(m: Machine) -> bool:
    return (all(x.state != RUNNING and not x.fifo for x in m.ctx)
            and m._ld_dg is None)


def _period(m: Recorder, history: dict) -> int | None:
    """Smallest L (multiple of 4) such that the folds of the last 3L ticks repeat with
    period L and the architectural state now equals the state L ticks ago."""
    now = m.now
    window = {}
    for t, x in reversed(m.xs):
        if t < now - 3 * MAX_PERIOD:
            break
        window[t] = x
    seq = [window.get(t) for t in range(now - 3 * MAX_PERIOD, now)]
    arch = _arch(m)
    for L in range(4, MAX_PERIOD + 1, 4):
        w = max(3 * L, CHUNK)                   # a short burst of waits is not a pattern
        if now - w < 0:
            break
        if history.get(now - L) == arch and seq[-w + L:] == seq[-w:-L]:
            return L
    return None


TIMED_WAITS = {0x23, 0x31, 0x3D}    # WAITT, WAITP, GETL: they end at tmr at the latest


def _parked_until(m: Machine, L: int) -> int | None:
    """Ticks to the nearest deadline more than a period L ahead that a running context is
    waiting on (None if none). A context in a long timed wait repeats the same state every
    slot, so a pattern found while it waits is steady only until it wakes: qi_rx waits its
    40 ms tWake, and the bench, stopping later than that, found a different state. A
    deadline within a period is part of the pattern (a timed loop) and comes back every
    period."""
    near = None
    for k, x in enumerate(m.ctx):
        if x.state == RUNNING and m.imem[m.imem_index(k, x.pc)] >> 24 in TIMED_WAITS \
                and not reached(m.now, x.tmr):
            d = (x.tmr - m.now) & M32
            if d > L and (near is None or d < near):
                near = d
    return near


def _phase(m: Machine) -> list:
    """The part of a snapshot a steady pattern cycles through: contexts and pins."""
    out, oe = m.outputs()
    return [[[x.state, x.pc] + list(x.r) for x in m.ctx], default_board(m.now, out, oe)]


def find_on_orbit(dg0: int, folds: list[int], target: int, m_max: int) -> int | None:
    """Number of folds m <= m_max after which the orbit from dg0 reaches target."""
    d, n = dg0, len(folds)
    for m in range(m_max + 1):
        if d == target:
            return m
        d = fold(d, folds[m % n])
    return None


def predict(image) -> dict:
    m = Recorder(image)
    history: dict[int, tuple] = {}
    while m.now < MAX_TICKS:
        for _ in range(CHUNK):
            m.run(1, stop_when_idle=False)
            if m.now % 4 == 0:
                history[m.now] = _arch(m)
            if _halted(m):
                # A context that faults releases its pins, and the release folds into the
                # digest an edge later; a halt keeps its pins and folds nothing more. So the
                # prediction is taken a barrel round after the last context stopped.
                m.run(SETTLE, stop_when_idle=False)
                return dict(kind="halt", ticks=m.now, digest=m.dg, **snapshot(m))
        history = {t: s for t, s in history.items() if t >= m.now - MAX_PERIOD - 8}
        m.xs = [(t, x) for t, x in m.xs if t >= m.now - 3 * MAX_PERIOD]
        L = _period(m, history)
        if L is not None:
            parked = _parked_until(m, L)
            # Stage 5 waits past t0 before sampling. Continue the model if that
            # delay alone outlasts this period of steady behaviour, as in SD start-up.
            if parked is not None and parked <= STEADY_GUARD_US * F_CLK // 1_000_000:
                continue
            t0, dg0 = m.now, m.dg
            folds = [x for t, x in m.xs if t >= t0 - L]       # one period, in order
            snap = snapshot(m)
            # The state after each fold of the next period: a program that polls in a loop
            # of several instructions (the capture-unit readers) stops at any point of it,
            # and the orbit index says which. Kept only where it varies. The bench reads the
            # pins while the chip runs, some microseconds before its STOP lands (STOP releases
            # them), so where they move inside the period (XY2-100's 2 MHz clock) they can be
            # at any level of it: every level the period holds is listed, in order of first
            # appearance.
            phases, n0, levels = [], len(m.xs), [snap["uio"]]
            while m.now < t0 + L:
                m.run(1, stop_when_idle=False)
                while len(m.xs) > n0:
                    n0 += 1
                    phases.append(_phase(m))
                u = default_board(m.now, *m.outputs())   # (the pins only)
                if u not in levels:
                    levels.append(u)
            # Self-check: run on and find the new digest on the predicted orbit. A pattern
            # that breaks (e.g. a FIFO-full wait inside a slow protocol) is not steady. A
            # pattern inside a long timed wait holds only until it ends: the check stays
            # before that, and the prediction says so (until, an absolute tick), so the
            # bench must stop before it, and checks that it did.
            more = max(3 * L, 4 * CHUNK) + 1
            if parked is not None:
                more = min(more, parked - 1)
            if more <= 2 * L:
                history = {}                                    # no room to check: go on
                continue
            m.run(more - L, stop_when_idle=False)
            if find_on_orbit(dg0, folds, m.dg, (more // L + 1) * len(folds)) is not None:
                extra = {} if parked is None else {"until": t0 + parked}
                if len(phases) == len(folds) and any(ph != [snap["ctx"], snap["uio"]] for ph in phases):
                    extra["phases"] = phases
                if len(levels) > 1:
                    extra["uio_levels"] = levels
                return dict(kind="steady", t0=t0, dg0=dg0, period=L, folds=folds, **snap, **extra)
            history = {}
    return dict(kind="none", ticks=m.now, **snapshot(m))


def no_prediction(image) -> dict:
    """A program with no prediction the Pico can hold: judged after the run (replay_check.py)."""
    return dict(kind="replay", ticks=REPLAY_TICKS)


def uart_bytes(image, pin: int, baud: int, ticks: int) -> list[int]:
    rx = UartRx(pin, 25e6 / baud)
    m = Machine(image, Board(rx))
    m.run(ticks + 4000, stop_when_idle=False)
    return rx.bytes


def pin_trace(image, ticks: int) -> list[tuple[int, int, int]]:
    m = Machine(image)
    m.run(ticks, stop_when_idle=False)
    out, prev = [], None
    for p in m.pins:
        v = (p["uio_out"], p["uio_oe"])
        if v != prev:
            out.append((p["t"], *v))
            prev = v
    return out


def bundle(fw: Path, name: str | None = None, overrides: dict | None = None, *,
           allow_uncertified: bool = False) -> dict:
    if overrides:
        src = "".join(f".equ {fw.stem}.{k}, {v}\n" for k, v in overrides.items())
        image = assemble(src + f'.include "{fw.name}"\n', base_dir=fw.parent, name=fw.name)
    else:
        image = assemble_file(fw)
    certs = certify(image)
    if not allow_uncertified and (not certs or any(c.status != "CHECKED" for c in certs)):
        detail = "; ".join(str(c) for c in certs if c.status != "CHECKED") or "no enabled context"
        raise ValueError(f"{fw.name}: expected CHECKED for every enabled context ({detail})")
    used = [i for i, w in enumerate(image.words) if w]
    # a paged image (one that spans, 3.1) keeps its page layout, 256 words a page
    paged = len(image.words) > 256
    out = {
        "name": name or fw.name,
        "words": image.words[: (max(used) + 1) if used else 0],
        "tape": {str(a): image.tape[a] for a in image.tape_used},
        "cfg": [image.ctx_enable_mask, image.entry_pcs_packed, image.pin_owned_mask,
                image.pin_owner_packed, image.pin_od_mask, image.ctx_bank_mask,
                image.ctx_pair_mask]
               # WRITE_CFG bytes 14 and 15 only for a paged image: every other bundle is as
               # before (bringup.py sends 0 for a field the bundle leaves out)
               + ([image.ctx_page_packed, image.ctx_span_mask] if paged else [])
               + ([image.ctx_under_mask] if paged and image.ctx_under_mask else []),
        "expect": predict(image) if fw.name not in NO_PREDICT else no_prediction(image),
        # The lower bound on min_lead. A context without events can have no finite
        # bound, as can an uncertified context in a diagnostic bundle.
        "cert": [[c.ctx, c.status, int(c.min_lead) if math.isfinite(c.min_lead) else None]
                 for c in certs],
    }
    e = out["expect"]
    if e["kind"] == "halt":                     # read by escapement_demo.py
        out["expect_digest"] = e["digest"]
        out["expect_ticks"] = e["ticks"]
    if overrides and overrides.get("STREAM"):  # the region escapement_demo.stream reads
        out["stream"] = {"base": overrides["BASE"], "lim": overrides["LIM"]}
    if fw.name in SMOKE_UART and not overrides:
        pin, baud = SMOKE_UART[fw.name]
        ticks = e.get("ticks", e.get("t0", 0))
        out["uart"] = {"pin": pin, "baud": baud, "bytes": uart_bytes(image, pin, baud, ticks)}
    return out


def write_bundle(dst: Path, stem: str, b: dict, inline: int = PHASES_INLINE) -> None:
    """<stem>.json into dst. A phase list longer than `inline` bytes goes to <stem>.phases
    beside it, one phase a line (expect gains phases_file and phases_n in place of phases),
    and a fold list longer than that to <stem>.folds, 4 bytes a fold, little-endian
    (folds_file and folds_n in place of folds): the board reads both a value at a time."""
    e = dict(b["expect"])
    side = dst / (stem + ".phases")
    ph = e.get("phases")
    if ph is not None and len(json.dumps(ph)) > inline:
        del e["phases"]
        e.update(phases_file=side.name, phases_n=len(ph))
        side.write_text("".join(json.dumps(x) + "\n" for x in ph), newline="\n")
    elif side.exists():
        side.unlink()
    fside = dst / (stem + ".folds")
    fo = e.get("folds")
    if fo is not None and len(json.dumps(fo)) > inline:
        del e["folds"]
        e.update(folds_file=fside.name, folds_n=len(fo))
        fside.write_bytes(b"".join(x.to_bytes(4, "little") for x in fo))
    elif fside.exists():
        fside.unlink()
    (dst / (stem + ".json")).write_text(json.dumps(dict(b, expect=e)), newline="\n")


def main(argv: list[str]) -> None:
    trace = "--trace" in argv
    args = [a for a in argv if a != "--trace"]
    if any(a.startswith("-") for a in args):          # --help and typing mistakes: not a folder's name
        print(__doc__)
        raise SystemExit(0 if {"-h", "--help"} & set(args) else 2)
    dst = Path(args[0] if args and not args[0].endswith(".asm") else "bundles")
    files = [Path(a) for a in args if a.endswith(".asm")]
    if not files:
        files = sorted(p for p in (ROOT / "firmware").glob("*.asm") if p.name not in SKIP)
    dst.mkdir(parents=True, exist_ok=True)
    jobs = [(fw, fw.stem, None) for fw in files]
    if not any(a.endswith(".asm") for a in args):          # the default set: variants too
        jobs += [(ROOT / "firmware" / f, n, o) for n, (f, o) in VARIANTS.items()]
    for fw, stem, overrides in jobs:
        b = bundle(fw, stem + ".json" if overrides else None, overrides)
        write_bundle(dst, stem, b)
        e = b["expect"]
        detail = {"halt": lambda: f"digest 0x{e['digest']:08x} at tick {e['ticks']}",
                  "steady": lambda: f"digest 0x{e['dg0']:08x} at tick {e['t0']}, "
                                    f"period {e['period']} ticks, {len(e['folds'])} folds",
                  "replay": lambda: f"run {e['ticks']} ticks, judged by replay_check.py",
                  "none": lambda: f"no prediction within {e['ticks']} ticks: faults and "
                                  "leads only"}[e["kind"]]()
        print(f"{b['name']:24s} {e['kind']:7s} {detail}")
        if trace and not overrides:
            ticks = e.get("ticks", e.get("t0", 0)) + 1000
            rows = "".join(f"{t},{o:#04x},{oe:#04x}\n" for t, o, oe in pin_trace(assemble_file(fw), ticks))
            (dst / (fw.stem + ".pins.csv")).write_text("tick,uio_out,uio_oe\n" + rows)


if __name__ == "__main__":
    main(sys.argv[1:])
