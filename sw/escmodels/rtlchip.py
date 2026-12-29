"""The world around a translated chip (escrtl): plays a list of input words into the program's
pins and reads its outputs after every step, as escrtl.original does with the Verilog.

`Player` is a pair of board callables for the ISS or the RTL. One word is one step:

- a chip with a clock pin gets each word with the falling edge and then a rising edge, `period`
  ticks apart, high for `high` ticks; the outputs are read just before the next rising edge;
- a chip whose program polls for any change gets a new word every `period` ticks and is read
  just before the next one;
- a chip that keeps its own time samples every `period` ticks; the word changes `lead` ticks
  before the sample, and the outputs, which come shortly before the next sample, are read
  `lead` ticks after it.
"""

from __future__ import annotations


def first_sample(image) -> int:
    """The tick, counted from the start, of a timer program's first look at its pins; of one
    without inputs, the tick at which its first step begins."""
    from esciss import Machine
    m = Machine(image)
    m.run(400, stop_when_idle=False)
    looks = [c["t"] for c in m.commits if c["insn"] >> 24 == 0x30 and not c["ctx"] & 1]
    waits = [c["t"] for c in m.commits if c["insn"] >> 24 == 0x23 and not c["ctx"] & 1 and c["post"]["pc"] != c["pc"]]
    return looks[0] if looks else waits[0]


class Player:
    def __init__(self, chip, image, words, period: int | None = None, high: int | None = None, start: int = 400):
        self.chip, self.words = chip, list(words)
        sym = image.symbols
        self.period = p = period or sym["PERIOD"]
        self.high = high or sym.get("HIGH", 0) if chip.clock == "pin" else 0
        self.lead = 28 if "FIRST" in sym else 12         # a helper reads its bank before the chip's own sample
        self.start = start
        if chip.clock == "timer":
            self.start = first_sample(image) - self.lead     # the first word is the chip's first step
        self.od = {int(x[1]) for x in chip.spec.get("open_drain", ())}
        self.clk = {"A": 0, "B": 0}
        if chip.clock == "pin":
            b, i = chip.inputs[chip.clk_pin]
            self.clk[b] = 1 << i
        # each word as levels on the two banks
        self.level = [tuple(sum((w >> i & 1) << n for i, (b, n) in chip.inputs.items() if b == bank) for bank in "AB") for w in self.words]
        self.outs = sorted({(b, n) for b, n, _, _ in chip.outputs}, reverse=True)
        self.mine = sum(1 << n for b, n in chip.inputs.values() if b == "A")
        # just before the next rising edge; before the next word; after the next sample
        after = p - self.high - 1 if chip.clock == "pin" else 2 * self.lead if chip.clock == "timer" else -1
        self.read_at = {self.change(k + 1) + after: k for k in range(len(self.words))}
        self.seen: list = [None] * len(self.words)
        self.a = (0, 0)

    def change(self, k: int) -> int:
        """The tick at which word k is on the pins."""
        return self.start + k * self.period

    def end(self) -> int:
        return self.change(len(self.words) + 1) + 2 * self.lead + 4

    def drive(self, t: int, bank: int) -> int:
        k = (t - self.start) // self.period
        clk = self.clk["AB"[bank]]
        idle = 0 if self.chip.clk_rise else clk
        if k < 0:
            return self.level[0][bank] & ~clk | idle
        k = min(k, len(self.level) - 1)          # the last word stays, and gets one more edge
        v = self.level[k][bank] & ~clk
        return v | (clk ^ idle if clk and t - self.change(k) >= self.period - self.high else idle)

    # the board callables of the ISS and the co-simulation
    def bank_a(self, t: int, out: int, oe: int) -> int:
        self.a = (out, oe)
        v = self.drive(t, 0) & self.mine | 0xFF & ~self.mine
        od = sum(1 << p for p in self.od)
        low, full = oe & ~out & od, oe & ~od
        return (v & ~full | out & full) & ~low & 0xFF

    def bank_b(self, t: int, ob: int) -> int:
        k = self.read_at.get(t)
        if k is not None and t >= 0:
            self.seen[k] = shown(self.outs, self.od, *self.a, ob)
        return self.drive(t, 1)


def shown(outs, od, out: int, oe: int, ob: int) -> str:
    """Two characters for each output, its level and whether it drives, as the original's lists have them."""
    s = ""
    for b, p in outs:
        if b == "B":
            s += f"{ob >> p & 1}1"
        elif p in od:
            s += f"0{int(oe >> p & 1 and not out >> p & 1)}"
        else:
            s += f"{out >> p & 1}{oe >> p & 1}"
    return s


def differences(seen: list[str], expected: list[str]) -> list[tuple[int, str, str]]:
    """The steps where a pin the original defines is not what the program shows. A level counts
    only while the pin is driven (its enable is 1); x in the original is either."""
    bad = []
    for k, (s, e) in enumerate(zip(seen, expected)):
        for i in range(0, len(e), 2):
            if s is None or e[i + 1] != "x" and (s[i + 1] != e[i + 1] or e[i + 1] == "1" and e[i] != "x" and s[i] != e[i]):
                bad.append((k, s, e))
                break
    return bad
