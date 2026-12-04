"""Read the puzzle's example_inputs.vcd (given by path, never copied into this repository).

Returns the events as (time_ps, {signal: value}) with values '0', '1', 'x' or a binary
string for O. Only the six top-level signals the file declares are expected.
"""

from __future__ import annotations

from pathlib import Path


def read_vcd(path: Path) -> list[tuple[int, dict[str, str]]]:
    codes: dict[str, str] = {}
    events: list[tuple[int, dict[str, str]]] = []
    header, time, cur = True, 0, {}
    for raw in Path(path).read_text().splitlines():
        line = raw.strip()
        if header:
            if line.startswith("$var"):
                parts = line.split()
                codes[parts[3]] = parts[4]
            elif line.startswith("$enddefinitions"):
                header = False
            continue
        if not line or line.startswith("$"):
            continue
        if line[0] == "#":
            if cur:
                events.append((time, cur))
            time, cur = int(line[1:]), {}
        elif line[0] in "01xXzZ":
            cur[codes[line[1:]]] = line[0].lower()
        elif line[0] in "bB":
            value, code = line.split()
            cur[codes[code]] = value[1:].lower()
    if cur:
        events.append((time, cur))
    if set(codes.values()) != {"clk", "rst_n", "enable", "I", "O", "success"}:
        raise ValueError(f"unexpected signals {sorted(codes.values())}")
    return events


def vcd_cycles(path: Path) -> tuple[list[tuple[int, int, int]], list[dict[str, int | None]]]:
    """The VCD as clock cycles: inputs (rst_n, enable, I) set while clk is low before each
    rising edge, and the outputs the file states just after that edge (None if unknown or
    unstated). Checks that inputs only change while clk is low."""
    state = {"clk": "0", "rst_n": "0", "enable": "0", "I": "0", "O": "x", "success": "x"}
    cycles: list[tuple[int, int, int]] = []
    after: list[dict[str, int | None]] = []
    for _, ch in read_vcd(path):
        rises = ch.get("clk") == "1" and state["clk"] == "0"
        if rises and any(k in ch for k in ("rst_n", "enable", "I")):
            raise ValueError("an input changes on a rising edge")
        if rises:
            cycles.append((int(state["rst_n"]), int(state["enable"]), int(state["I"])))
        state.update(ch)
        if rises:
            o, s = state["O"], state["success"]
            after.append({"O": int(o, 2) if set(o) <= {"0", "1"} else None,
                          "success": int(s) if s in "01" else None})
    return cycles, after


class VcdReplay:
    """The VCD's inputs, time-scaled, as a bank B device (clk B0, rst_n B1, enable B2, I B3),
    judged by the VCD's own outputs: just before each rising clk edge, O and success must be
    what the file states there (unknown values are skipped).

    An event at time T ps happens on tick `start + T * ticks_per_ns // 1000`. Pair it with a
    bank A `probe` (escmodels.starchip.LevelProbe) to read O.
    """

    PINS = {"clk": 0, "rst_n": 1, "enable": 2, "I": 3}

    def __init__(self, path, ticks_per_ns: int, start: int = 2000):
        self.changes: list[tuple[int, int]] = []     # (tick, input levels from then on)
        self.checks: list[tuple[int, int | None, int | None]] = []  # (tick, O, success)
        state = {"clk": "0", "rst_n": "0", "enable": "0", "I": "0", "O": "x", "success": "x"}
        for time_ps, ch in read_vcd(path):
            tick = start + time_ps * ticks_per_ns // 1000
            if ch.get("clk") == "1" and state["clk"] == "0":
                o, s = state["O"], state["success"]
                self.checks.append((tick, int(o, 2) if set(o) <= {"0", "1"} else None,
                                    int(s) if s in "01" else None))
            state.update(ch)
            levels = sum(int(state[n] == "1") << b for n, b in self.PINS.items())
            if self.changes and self.changes[-1][0] == tick:
                self.changes[-1] = (tick, levels)
            else:
                self.changes.append((tick, levels))
        self.end = self.changes[-1][0] + 4 * ticks_per_ns * 10
        self.seen_b: dict[int, int] = {}
        self._i = 0

    def step(self, t: int, bus: int) -> tuple[int, int]:
        self.seen_b[t] = bus
        while self._i + 1 < len(self.changes) and self.changes[self._i + 1][0] <= t:
            self._i += 1
        v = self.changes[self._i][1] if self.changes and self.changes[0][0] <= t else 0
        return (~v & 0xF, v & 0xF)

    def errors(self) -> list[str]:
        return []

    def judge(self, probe) -> tuple[list[str], list[int]]:
        """(differences from the VCD, the nonzero O bytes seen at the checks)."""
        diffs, shown = [], []
        for tick, o, s in self.checks:
            got_o, got_s = probe.seen[tick], (self.seen_b[tick] >> 4) & 1
            if o is not None and got_o != o:
                diffs.append(f"tick {tick}: O {got_o:#04x}, VCD {o:#04x}")
            if s is not None and got_s != s:
                diffs.append(f"tick {tick}: success {got_s}, VCD {s}")
            if got_o:
                shown.append(got_o)
        return diffs, shown
