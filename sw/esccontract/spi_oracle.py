"""SPI target oracle: a controller that chooses every edge inside the envelope, and a judge
of MISO. Nothing here reads the program.

`plan_frames()` turns frames (command, address, length) and per-edge choices into a
waveform for SCK, MOSI and CS. `observe()` runs an image against it with the tape preset
(as WRITE_TAPE leaves it) and records MISO at every tick. `judge()` checks, for READ frames,
the bit the controller samples at each rising edge of the data phase, MISO's set-up before
and hold after that edge, that MISO stays idle outside the data phase, and that it is idle
again within t_release of CS rising. For bank B, idle is high: a split output pin cannot
float.
"""

from __future__ import annotations

from dataclasses import dataclass

from esciss import Machine


@dataclass(frozen=True)
class Frame:
    command: int
    address: int = 0
    data_bytes: int = 1          # bytes clocked after the address
    cut_bits: int = 0            # CS rises this many bits into the last byte (0: whole bytes)


def edge_choices(contract, frames, rng=None):
    """Durations in ticks for every phase; the minimum, or with rng a hostile mix."""
    t = contract.ticks
    pick = (lambda lo: lo) if rng is None else (lambda lo: rng.choice([lo, lo, lo + rng.randint(0, 3 * lo)]))
    out = []
    for f in frames:
        bits = 8 * (2 + f.data_bytes) - (8 - f.cut_bits if f.cut_bits else 0)
        out.append({"lead": pick(t("peer.t_lead")), "lag": pick(t("peer.t_lag")), "idle": pick(t("peer.t_idle")),
                    "high": [pick(t("peer.t_sck_high")) for _ in range(bits)],
                    "low": [pick(t("peer.t_sck_low")) for _ in range(bits)]})
    return out


def waveform(contract, frames, choices, start=200):
    """Edges as (tick, SCK, MOSI, CS) changes, plus the rising-edge ticks of each data bit."""
    mode = contract.options.get("mode", 0)
    cpol = 1 if mode in (2, 3) else 0
    rows = [(0, cpol, 0, 1)]
    now = start
    frames_out = []
    for f, ch in zip(frames, choices):
        mosi_bits = [(f.command >> (7 - i)) & 1 for i in range(8)] + [(f.address >> (7 - i)) & 1 for i in range(8)]
        mosi_bits += [(i * 5 + f.command) & 1 for i in range(8 * f.data_bytes)]
        bits = len(ch["high"])
        cs_fall = now
        rows.append((now, cpol, mosi_bits[0], 0))          # CS falls; mode 0 sets MOSI here
        now += ch["lead"]
        rises = []
        for i in range(bits):
            if cpol:                                          # mode 3: fall, (MOSI), rise
                rows.append((now, 0, mosi_bits[i], 0))
                now += ch["low"][i]
                rows.append((now, 1, mosi_bits[i], 0))
                rises.append(now)
                now += ch["high"][i]
            else:                                             # mode 0: rise, fall, (next MOSI)
                rows.append((now, 1, mosi_bits[i], 0))
                rises.append(now)
                now += ch["high"][i]
                nxt = mosi_bits[i + 1] if i + 1 < bits else mosi_bits[i]
                rows.append((now, 0, nxt, 0))
                now += ch["low"][i]
        now += ch["lag"] - (ch["high"][-1] if cpol else ch["low"][-1])
        now = max(now, rows[-1][0] + 1)
        rows.append((now, cpol, rows[-1][2], 1))
        frames_out.append({"frame": f.__dict__, "cs_fall": cs_fall, "cs_rise": now, "rises": rises})
        now += ch["idle"]
    return rows, frames_out, now


class Controller:
    """Drives SCK, MOSI and CS from the waveform; records MISO as the chip presents it."""

    def __init__(self, contract, rows, bank):
        self.rows, self.i = rows, 0
        self.p = contract.pins
        self.bank = bank
        self.level = rows[0][1:]
        self.miso = []                                     # (tick, level) changes

    def _inputs(self, tick):
        while self.i + 1 < len(self.rows) and self.rows[self.i + 1][0] <= tick:
            self.i += 1
        sck, mosi, cs = self.rows[self.i][1:]
        return (sck << self.p["SCK"]) | (mosi << self.p["MOSI"]) | (cs << self.p["CS"])

    def _see(self, tick, level):
        if not self.miso or self.miso[-1][1] != level:
            self.miso.append((tick, level))

    def board_a(self, tick, out, oe):
        if tick < 0:
            return 0xFF
        m = 1 << self.p["MISO"]
        self._see(tick, int(bool(out & m)) if oe & m else 1)    # released: pulled up
        mine = (1 << self.p["SCK"]) | (1 << self.p["MOSI"]) | (1 << self.p["CS"])
        return (self._inputs(tick) | (0xFF & ~mine & ~m) | ((out if oe & m else m) & m)) & 0xFF

    def board_b(self, tick, ob):
        if tick < 0:
            return 0
        self._see(tick, (ob >> self.p["MISO"]) & 1)            # bank B: released reads high
        return self._inputs(tick) & 0x1F


def observe(image, contract, frames, choices, tape, ctx=None, bank=None, pins=None):
    bank = bank or contract.options.get("bank", "A")
    ctx = contract.context if ctx is None else ctx
    if pins:
        contract = _with_pins(contract, pins)
    rows, frames_out, end = waveform(contract, frames, choices)
    master = Controller(contract, rows, bank)
    machine = Machine(image, board=master.board_a if bank == "A" else None,
                      board_b=master.board_b if bank == "B" else None, record=False)
    for a, v in enumerate(tape):
        machine.tape[a] = v
    machine.run(end + contract.ticks("controller.t_release") + 400, stop_when_idle=False)
    return {"miso": master.miso, "frames": frames_out, "fault": bool(machine.ff.valid),
            "state": machine.ctx[ctx].state, "end": machine.now}


def _with_pins(contract, pins):
    from dataclasses import replace
    return replace(contract, pins=dict(pins), options=dict(contract.options))


def level_at(changes, tick):
    level = 1
    for t, v in changes:
        if t > tick:
            break
        level = v
    return level


def judge(contract, tape, obs):
    t = contract.ticks
    setup, hold, release = t("controller.t_setup"), t("controller.t_hold"), t("controller.t_release")
    read = contract.command.get("read", 0x03)
    found = []
    changes = obs["miso"]
    allowed = []                                            # windows in which MISO may carry data
    for fo in obs["frames"]:
        f = fo["frame"]
        rises = fo["rises"]
        if f["command"] == read and len(rises) >= 16:           # command and address complete
            data_rises = rises[16:]
            for i, r in enumerate(data_rises):
                byte = tape[(f["address"] + i // 8) % 256] & 0xFF
                want = (byte >> (7 - i % 8)) & 1
                got = level_at(changes, r)
                if got != want:
                    found.append({"rule": "data", "tick": r, "bit": i, "expected": want, "observed": got})
                before = [c for c, _ in changes if r - setup < c <= r]
                if before:
                    found.append({"rule": "controller.t_setup", "tick": r, "change": before[-1]})
                after = [c for c, _ in changes if r < c <= r + hold]
                if after:
                    found.append({"rule": "controller.t_hold", "tick": r, "change": after[0]})
            allowed.append((rises[15], fo["cs_rise"] + release))
        # After CS rises MISO must be idle (high) by cs_rise + t_release.
        if level_at(changes, fo["cs_rise"] + release) != 1:
            found.append({"rule": "controller.t_release", "tick": fo["cs_rise"] + release})
    # MISO low outside every data window: driven when it should be idle.
    for c, v in changes:
        if v == 0 and not any(a < c <= b for a, b in allowed):
            found.append({"rule": "idle-miso", "tick": c})
            break
    if obs["fault"]:
        found.append({"rule": "no-fault", "tick": obs["end"]})
    return sorted(found, key=lambda v: v["tick"])
