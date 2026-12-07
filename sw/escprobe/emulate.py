"""The device emulated: an I2C target for the chip that accepts the window the probe measured.

The probe (escprobe.i2c, search) measures, for an I2C target, the shortest SCL low and high
phases and the least data setup and hold it still acknowledges. This module turns such a
measurement back into a device: a chip program that answers its address exactly when
those minimums are kept, so the chip can stand in for the part it measured, and the probe
run against the stand-in must find the same numbers as on the part.

Two units of the chip do the work, so the program only decides:

- The **bus timing monitor** checks the window. Each measured minimum becomes one of its
  four rules (SCL low: SCL fall to rise; SCL high: rise to fall; data setup: an SDA edge to
  SCL's rise; data hold: SCL's fall to the next SDA edge), exact to the tick
  (22-BUS-MONITOR). A quantity measured only as a bound (the part took the shortest value
  the probe can send, "accepts lo") gets no rule: nothing shorter was ever seen refused.
- The **capture unit** reads the bits. It records every change of SCL and SDA with its
  tick into a ring on the tape, and the program follows the records, so a bit is read
  from the record of SCL's rise however short the phases around it; polling the pins would
  miss a two-tick low phase that the real part accepts.

The program clears the monitor's counts at each START (and after each acknowledgement),
reads the eight bits of a byte, and at the eighth rise, with the byte whole, decides
whether it is its address with R/W = 0. The eighth fall it watches on the pin rather than
through the records, which may be behind, checks that no rule was broken since the clear,
and acknowledges by holding SDA low through the ninth clock. On the ISS that is 22 to 24
ticks after the eighth fall, or 64 to 68 after the eighth rise when the high phase is short and
the rise's record is still being read at the fall, whichever is later: with Fast mode's
shortest high phase (0.6 us, 30 ticks at 50 MHz) 34 ticks, 0.68 us, inside the 0.9 us a
part has; with the 10 ticks the SSD1306 was measured to accept, 54 to 58 ticks. Data bytes after an
acknowledged address are taken in the same way, each acknowledged only if it kept the
window: the measurement was made on the address byte only, so that is an extrapolation.
A read (R/W = 1) is not acknowledged: the emulator receives, it has nothing to send. It
never stretches the clock, as an SSD1306 does not. It runs paired (`.pair`), a commit
every 2 ticks, so its partner context stays off.

What it does not do as the part does. A STOP or repeated START during the eighth bit's
high phase is not seen (the program is waiting for the fall on the pin). Its own release
of SDA after the ninth clock, which it times from that fall's record, is an edge on the bus
like any other: when the next byte starts with a 1 and the controller's own data edge came
earlier, the setup rule measures from the release. With the measured 2 ticks that never
matters (against i2c_ctrl the setup measured is its own, 58 ticks), but a window with a
long setup could refuse a controller whose low phase there is short. And it keeps up with
the records only while the bus leaves it time to process them, some 30 ticks a record
(about 15 paired instructions) on average over its 64-record ring.

Run against the chip's own controller, the emulator is also an instrument: the largest
minimum a controller still meets is that controller's shortest phase on the bus, so the
margin of firmware against the measured part can be read off (test_escprobe_emulate).

The window is read from the bench's console (`window_from_console`), so what is emulated is
what was measured, with the chip's clock it was measured at.
"""

from __future__ import annotations

import json
from pathlib import Path

OBS = "probe-obs "
RULES = ("low", "high", "setup", "hold")        # monitor rule k checks RULES[k]
CB, CL = 0x80, 0xC0                             # the capture ring: tape [CB, CL), 64 records
TB = 0xE0                                       # the four rules (8 words), then CAPT's word


def window_from_console(console: str | Path, addr7: int = 0x3C) -> dict:
    """The window probebench measured for `addr7`: {"f_chip", "low", "high", "setup",
    "hold", "source"}, each quantity its minimum in ticks, or None where the part accepted
    the shortest value the probe sends (a bound, not a minimum). A fuzzy edge counts at
    the value the part accepted on every try, so the emulator never refuses what the part
    always took."""
    win: dict = {"f_chip": None, "source": Path(console).name}
    for line in Path(console).read_text(encoding="utf-8-sig", errors="replace").splitlines():
        if not line.startswith(OBS):
            continue
        o = json.loads(line[len(OBS):])
        r = o.get("result")
        if r is None or r["addr"] != addr7:
            continue
        if r["ticks"] is None or r["control_acks"] or r["fault"]:
            raise ValueError(f"{r['mode']}: no clean measurement in {console}")
        f = r.get("f_chip") or 25_000_000            # consoles before f_chip was printed: 25 MHz
        if win["f_chip"] not in (None, f):
            raise ValueError("results at two clocks in one console")
        win["f_chip"] = f
        win[r["mode"]] = None if r["reason"] == "accepts lo" else r["ticks"]
    missing = [m for m in RULES if m not in win]
    if missing:
        raise ValueError(f"{console}: no result for {missing}")
    return win


def _rule(k: int, mode: str, mins: int | None, scl: int, sda: int) -> int:
    """Monitor rule k's MON word for `mode` (MIN = mins ticks), or a disabled rule."""
    if not mins:
        return k << 29
    if not 0 < mins < 65536:
        raise ValueError(f"{mode}: {mins} ticks does not fit the monitor")
    rise, fall, either = 1, 2, 3
    frm, to = {"low": ((scl, fall), (scl, rise)), "high": ((scl, rise), (scl, fall)),
               "setup": ((sda, either), (scl, rise)), "hold": ((scl, fall), (sda, either))}[mode]
    return (1 << 31) | (k << 29) | (frm[0] << 25) | (frm[1] << 23) | (to[0] << 19) | (to[1] << 17) | mins


def _byte(pre: str, sda_pin: int, on_eighth: list[str]) -> list[str]:
    """Read one byte from the capture records into r0 (bit 0 last), from SCL low; at the
    eighth rise run `on_eighth`. SDA moving while SCL is high is a START (-> start) or a
    STOP (-> idle_b), as the I2C rules make it, for bits 1 to 7."""
    return [
        f"{pre}_low:                      ; SCL low: an SDA change, or the rise of the next bit",
        "    CALL  next",
        "    TSTI  r1, SCL",
        f"    JZ    {pre}_low",
        "    SHL   r0, 1                 ; the rise: SDA in this record is the bit",
        "    TSTI  r1, SDA",
        f"    JZ    {pre}_n",
        "    ADDI  r0, 1",
        f"{pre}_n:",
        f"    DJNZ  {pre}_high",
        *on_eighth,
        f"{pre}_high:                     ; SCL high: its fall, or SDA moving (START, STOP)",
        "    CALL  next",
        "    TSTI  r1, SCL",
        f"    JZ    {pre}_low",
        "    MOV   r2, r1",
        f"    SHR   r2, {sda_pin}",
        "    XOR   r2, r0",
        "    TSTI  r2, 1",
        f"    JZ    {pre}_high                ; SDA as sampled (an epoch record)",
        "    TSTI  r1, SDA",
        "    JZ    start                 ; SDA fell: a repeated START",
        "    JMP   idle_b                ; SDA rose: a STOP, both lines high"]


def source(window: dict, addr7: int = 0x3C, scl_pin: int = 2, sda_pin: int = 3, ctx: int = 0,
           ack_pin: int | None = None) -> str:
    """The emulator's assembly source for `window` (see window_from_console). It reads SCL
    and SDA on `scl_pin` and `sda_pin` and acknowledges on `ack_pin` (default SDA's own
    pin): with another pin, wired to SDA, it needs to own neither bus line, so it can share
    a chip with a program that drives the bus (`with_probe`)."""
    ack_pin = sda_pin if ack_pin is None else ack_pin
    rules = [_rule(k, m, window.get(m), scl_pin, sda_pin) for k, m in enumerate(RULES)]
    bus = (1 << scl_pin) | (1 << sda_pin)
    capw = (1 << 31) | (1 << 24) | (bus << 16) | (CL << 8) | CB      # enable, ring, both pins
    told = ", ".join(f"{m} {window.get(m)}" if window.get(m) else f"{m} (bound only)" for m in RULES)
    tape = ", ".join(f"0x{w:08X}, 0" for w in rules)
    return "\n".join([
        f"; escprobe emulator: an I2C target at 0x{addr7:02X} with the measured window, in ticks:",
        f";   {told}",
        f";   measured at {window.get('f_chip')} Hz, {window.get('source', 'a window given')}",
        "; generated by sw/escprobe/emulate.py (see its docstring)",
        f".equ SCL, 1 << {scl_pin}",
        f".equ SDA, 1 << {sda_pin}",
        ".equ BUS, SCL | SDA",
        f".equ ACK, 1 << {ack_pin}             ; the pin it acknowledges on (wired to SDA)",
        f".equ ADDR_W, 0x{addr7 << 1:02X}            ; the address byte of a write",
        ".equ LAT, 8                     ; RDTIME .. EMIT is 6 ticks paired: deadline lead 2",
        ".equ FAR, 0xFFFFFF",
        ".equ KEEP, 1 << 16              ; MON: no rule written, only the clear",
        ".equ CLR, 1 << 31",
        f".pair {ctx}                       ; context {ctx ^ 2} stays off: a commit every 2 ticks",
        f".entry {ctx}, main",
        f".own {ack_pin}, {ctx}                  ; the only pin it drives (it never stretches SCL)",
        f".od {ack_pin}",
        f".tape 0x{TB:02X}, {tape}, 0x{capw:08X}",
        "",
        "main:",
        "    ADDT  10",
        "    EMIT  ACK, ACK, ACK         ; released",
        "    ADDT  FAR",
        f"    MOVI  r2, 0x{TB:02X}",
        "    LDLC  4",
        "rules:                          ; the monitor's four rules, from the tape",
        "    LDT   r0, r2, 0",
        "    LDT   r1, r2, 1",
        "    MON   r0, r1",
        "    ADDI  r2, 2",
        "    DJNZ  rules",
        "    LDT   r0, r2, 0",
        "    CAPT  r0                    ; every change of SCL and SDA into the ring",
        f"    MOVI  r3, 0x{CB:02X}                ; r3: the next record to read",
        "",
        "; ---- idle: a START is SDA falling while SCL is high, so it is a record of SCL high",
        "; and SDA low straight after one of both high",
        "idle_a:",
        "    CALL  next",
        "    MOVI  r2, BUS",
        "    AND   r1, r2                ; (next leaves the bank's other pins in r1)",
        "    CMPI  r1, BUS",
        "    JNZ   idle_a",
        "idle_b:                         ; the last record: both lines high",
        "    CALL  next",
        "    MOVI  r2, BUS",
        "    AND   r1, r2",
        "    CMPI  r1, BUS",
        "    JZ    idle_b",
        "    CMPI  r1, SCL",
        "    JNZ   idle_a",
        "start:                          ; a START or a repeated START",
        "    CALL  clear",
        "    MOVI  r0, 0                 ; the byte; its bit 0 is SDA as last sampled",
        "    LDLC  8",
        "high0:                          ; SCL still high after the START, SDA low",
        "    CALL  next",
        "    TSTI  r1, SCL",
        "    JZ    a_low",
        "    TSTI  r1, SDA",
        "    JNZ   idle_b                ; SDA rose: a STOP",
        "    JMP   high0",
        "",
        "; ---- the address byte",
        *_byte("a", sda_pin, [
            "    CMPI  r0, ADDR_W            ; the eighth rise: the byte is whole",
            "    JNZ   idle_a                ; not our address, or a read: no acknowledgement",
            "    JMP   ack"]),
        "",
        "; ---- the data bytes after an acknowledged address: each acknowledged as it was",
        "data:",
        "    CALL  clear                 ; each byte is judged on its own",
        "    MOVI  r0, 0",
        "    LDLC  8",
        *_byte("d", sda_pin, ["    JMP   ack"]),
        "",
        "; ---- the eighth fall, watched on the pin (the records are behind), then the monitor",
        "ack:",
        "    WAITP SCL, 0",
        "    JNZ   ack",
        "    GETM  r2, 0                 ; rules broken since the clear (the high just ended too)?",
        "    CMPI  r2, 0",
        "    JNZ   idle_a                ; yes: no acknowledgement",
        "    RDTIME r1",
        "    ADDI  r1, LAT",
        "    SETT  r1",
        "    EMIT  ACK, 0, ACK           ; acknowledge: SDA low through the ninth clock",
        "    ADDT  FAR",
        "ack_hi:                         ; the records up to the ninth rise (our own SDA fall",
        "    CALL  next                  ; among them, with SCL low)",
        "    TSTI  r1, SCL",
        "    JZ    ack_hi",
        "ack_lo:",
        "    CALL  next",
        "    TSTI  r1, SCL",
        "    JNZ   ack_lo",
        "    RDTIME r1",
        "    ADDI  r1, LAT",
        "    SETT  r1",
        "    EMIT  ACK, ACK, ACK         ; release after the ninth fall",
        "    ADDT  FAR",
        "    JMP   data",
        "",
        "; ---- next: r1 = the bank's levels in the next capture record (waits for one)",
        "next:",
        "    GETC  r2",
        "    XOR   r2, r3",
        "    TSTI  r2, 0xFF              ; the capture unit's write pointer is r3: none new",
        "    JZ    next",
        "    LDT   r1, r3, 0",
        "    ADDI  r3, 1",
        f"    CMPI  r3, 0x{CL:02X}",
        "    JNZ   nx_lv",
        f"    MOVI  r3, 0x{CB:02X}",
        "nx_lv:",
        "    SHR   r1, 24                ; the levels",
        "    RET",
        "",
        "; ---- clear: the monitor's counts and record (no rule changed)",
        "clear:",
        "    MOVI  r1, 0",
        "    MOVHI r1, KEEP >> 16",
        "    MOVI  r2, 0",
        "    MOVHI r2, CLR >> 16",
        "    MON   r1, r2",
        "    RET",
        ""])


def image(window: dict, addr7: int = 0x3C, **pins):
    from escasm import assemble
    return assemble(source(window, addr7, **pins), name=f"escprobe_emulate_{addr7:02x}.asm")


def with_probe(mode: str, window: dict, addr7: int, ack_pin: int = 7, ctx: int = 1):
    """One chip probing itself: the probe's trial program for `mode` (escprobe.i2c) on
    context 0, driving SCL and SDA on pins 2 and 3, and the emulator on context `ctx`
    (paired, so context ctx ^ 2 stays off), reading them and acknowledging on `ack_pin`,
    which the bench wires to SDA. The bench's way to run the emulator against the probe
    with one chip."""
    import tempfile
    from escasm import assemble

    from . import i2c
    with tempfile.TemporaryDirectory() as d:
        Path(d, "probe.asm").write_text(i2c.source(mode), encoding="utf-8", newline="\n")
        Path(d, "emu.asm").write_text(source(window, addr7, ctx=ctx, ack_pin=ack_pin),
                                      encoding="utf-8", newline="\n")
        return assemble('.include "probe.asm"\n.include "emu.asm"\n', base_dir=d,
                        name=f"escprobe_self_{mode}.asm")
