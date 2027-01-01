"""What `adb.asm` was tried with while it was written: python heldout/round3/development/adb_try.py [CLK_KHZ]

It shares no code with the checker but `bench.py`, and has no rules: it plays a few sessions and prints what the chip does
on the line and tells its host, to be read beside the brief. A few lines at the end compare the essentials."""
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "judges"))
import bench  # noqa: E402

KHZ = int(sys.argv[1]) if len(sys.argv) > 1 else 8000
US = KHZ / 1000


class Mac(bench.Party):
    def __init__(self, todo):
        super().__init__(1e6 / KHZ)
        self.todo, self.notes = todo, []

    def low(self, us, then):
        self.pull(0, 0)
        yield from self.wait(us)
        self.pull(0, bench.FREE)
        yield from self.wait(then)

    low_ = low

    def script(self):
        del self.low                                 # Party keeps its mask under this name
        self.low = 0
        for x in self.todo:
            self.notes.append((self.t, x))
            if x[0] == "pause":
                yield from self.wait(x[1])
            elif x[0] == "low":
                yield from self.low_(x[1], 300)
            elif x[0] == "cmd":
                yield from self.low_(800, 70)
                for i in range(7, 7 - (x[2] if len(x) > 2 else 8), -1):
                    yield from self.low_(*((35, 65) if x[1] >> i & 1 else (65, 35)))
                if len(x) < 3:
                    yield from self.low_(65, 1)
                    yield from self.until(0, 1)
            elif x[0] == "data":
                yield from self.wait(200)
                for b in [1] + [x[1] >> i & 1 for i in range(15, -1, -1)] + [0]:
                    yield from self.low_(*((35, 65) if b else (65, 35)))
            elif x[0] == "hold":                     # someone pulls the line low for so long, so long after the chip did
                yield from self.until(0, 0)
                yield from self.wait(x[1])
                yield from self.low_(x[2], 10)


Mac.low = property(lambda s: s.__dict__.get("_low", 0), lambda s, v: s.__dict__.__setitem__("_low", v), lambda s: None)


def play(job):
    (todo, words), text = job, []
    say = lambda *x: text.append(" ".join(map(str, x)))
    mac = Mac(todo)
    given = list(words)

    def script(h):
        for at, w in given:
            while h.t < at * US:
                yield
            yield from h.push(w)
    host = bench.Host(script, 0, 200)
    scope = bench.Scope(mac, host)
    us = sum({"pause": lambda x: x[1], "low": lambda x: x[1] + 300, "cmd": lambda x: 2200, "data": lambda x: 2010,
              "hold": lambda x: x[1] + x[2] + 300}[x[0]](x) for x in todo) + 500
    bench.simulate(bench.image("adb.asm", {"CLK_KHZ": KHZ}), scope, host, int(us * US))
    own = [(t, n) for (t, s), (n, _) in zip(scope.drives[0], scope.drives[0][1:]) if s == 0]
    out = []
    for (t, x), (t2, _) in zip(mac.notes, mac.notes[1:] + [(scope.t, 0)]):
        mine = [(a, b) for a, b in own if t <= a < t2]
        say(f"{t / US:9.1f} {x[0]} {x[1]:X}" if x[0] in ("cmd", "data") else f"{t / US:9.1f} {x}")
        if mine:
            say("             chip low:", " ".join(f"{(a - t) / US:.1f}+{(b - a) / US:.2f}" for a, b in mine))
            if len(mine) > 1:
                v = int("".join("1" if (b - a) / US < 50 else "0" for a, b in mine), 2)
                say(f"             {len(mine)} bits {v >> 1 & 0xFFFF:04X}")
                out.append((len(mine), v >> 1 & 0xFFFF))
            else:
                out.append((1, round((mine[0][1] - t) / US)))
    say("             host:", [f"{w:08X}" for w in host.words])
    return out, host.words, text


g = ("pause", 1500)
talk = ("pause", 2600)
A = ([g, ("cmd", 0x2C), g, ("cmd", 0x3C), talk, ("cmd", 0x3F), talk, ("cmd", 0x3C), talk, ("cmd", 0x3A), ("data", 0x8001), g,
          ("cmd", 0x3B), ("data", 0x08FE), g, ("cmd", 0x8F), talk, ("cmd", 0x3F), talk, ("low", 3000), g, ("cmd", 0x3F), talk],
         [(300, 0x1234)])
B = ([g, ("cmd", 0x3C), ("hold", 120, 40), g, ("cmd", 0x2C), g, ("cmd", 0x3C), talk, ("cmd", 0x3F), ("hold", 20, 60), g,
          ("cmd", 0x3B), ("data", 0x08FE), g, ("cmd", 0x3F), talk, ("cmd", 0x3B), ("data", 0x0800), g, ("cmd", 0x2C), g, ("cmd", 0x8F), talk],
         [(300, 0xF234), (17000, 0x5555)])
C = ([g, ("cmd", 0x30, 4), g, ("cmd", 0x3C), talk, ("low", 800), g, ("cmd", 0x3A), ("pause", 500), ("cmd", 0x3C), talk, ("cmd", 0x31), g,
          ("cmd", 0x2C), g, ("cmd", 0x00), g, ("cmd", 0x2C), g, ("cmd", 0x3C), talk],
         [(300, 1), (4000, 2), (15000, 3), (15500, 4), (16000, 5)])


if __name__ == "__main__":
    with ProcessPoolExecutor(3) as pool:
        a, b, c = pool.map(play, (A, B, C))
    print("\n".join(a[2] + b[2] + c[2]))
    essentials = [
        ("a service request, the word, register 3, moved, reset", [n if n == 18 else v for n, v in a[0]], [470, 18, 18, 18, 18]),
        ("the word sent", a[0][1], (18, 0x1234)), ("told", a[1], [0x10001234, 0x20008001, 0x30000008, 0x40000000]),
        ("told after collisions: FE is refused, 00 is not", b[1], [0x1000F234, 0x30000008]),
        ("nothing after the collision", [n for n, _ in b[0]], [2, 1, 18, 1, 18, 18]), ("service requests off", b[0][-1][1] & 0x2000, 0),
        ("told after bad commands", c[1], [0x10000001, 0x10000002, 0x40000000])]
    for what, got, want in essentials:
        if what.startswith("a service"):
            got = [470 if 1965 <= x <= 1975 else x for x in got]      # 300 us after the stop bit's fall, 1,670 us into the command
        print("ok " if got == want else "BAD", what, "" if got == want else (got, want))
