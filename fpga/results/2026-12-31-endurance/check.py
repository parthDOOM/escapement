"""python check.py : this record's numbers again from its logs, and where every wrong byte came from.

The ESP32's transfers follow from a seed (fpga/esp32/escbench/escbench.ino, i2cTask), so what the memory held before
any of them can be computed. For each wrong byte this prints what the address held before its last write, and what the
ESP32's own buffer held at the byte's place from the last read that was long enough."""
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "esp32"))
from espdata import byte_at, rnd  # noqa: E402

M = 0xFFFFFFFF
KINDS = {3: "nothing but the traffic", 0: "stops", 1: "stops, swaps, restarts", 2: "the same, pages rewritten"}


def transfer(seed, op):
    r = rnd(seed ^ 0xA5A5A5A5, op)
    a = r & 255
    if r >> 31:
        n = min(1 + (r >> 8 & 7), 8 - (a & 7))
        return "w", a, [byte_at(~seed & M, (8 * op + k) & M) for k in range(n)]
    return "r", a, min(1 + (r >> 8 & 15), 256 - a)


def wrong_byte(seed, op, what, addr, got, want, back=20000):
    first = max(1, op - back)
    mem = [byte_at(seed, i) if first == 1 else None for i in range(256)]
    before, buffer, good = [None] * 256, [None] * 16, 0
    for o in range(first, op + (what != "wrong")):       # a read without an address follows transfer `op`
        k, a, x = transfer(seed, o)
        if k == "w":
            for i, b in enumerate(x):
                before[a + i], mem[a + i] = mem[a + i], b
                good = 0 if a + i == addr else good
        else:
            buffer[:x] = mem[a:a + x]
            good += a <= addr < a + x
    k, a, n = transfer(seed, op)
    at = addr - a
    assert k == "r" and mem[addr] == want and (at < n if what == "wrong" else at == n), "the traffic is not rebuilt"
    why = ("the value before the last write, so a store was lost" if got == before[addr] else
           "what the ESP32's buffer held there from an earlier read" if at < n and got == buffer[at] else "neither")
    where = f"byte {at + 1} of {n}" if at < n else "read without an address"
    return f"{where}, right {good} times since its last write: {why}"


def main():
    for f in sorted(HERE.glob("[0-9]-*.txt")):
        t = f.read_text(encoding="utf-8")
        seed = int(re.search(r"> i2c 400 (\d+)", t)[1])
        stats = [json.loads(x) for x in re.findall(r'esp32: (\{"job":"i2c","ready".*?\})', t)]
        runs = [json.loads(x) for x in re.findall(r'pico: (\{.*"soaked".*\})', t)]
        end = stats[-1]
        faults = end["bad_ops"] + end["nack"] + end["timeout"] + end["other"]
        stops, swaps, updates = (sum(r[k] for r in runs) for k in ("stops", "swaps", "updates"))
        print(f"{f.name}: {end['ops']:,} transfers, {stops:,} stops, {swaps:,} swaps, {updates:,} after a restart, "
              f"{sum(sum(r['to']) for r in runs):,} takeovers, {end['wrong']} wrong, {end['nack']} not acknowledged, "
              f"{'PASS' if ' PASS ' in t else 'FAIL'}")
        assert all(r["bad"] is None and not r["tripwires"] for r in runs) and bool(faults) == bool(end["nack"])
        listed = re.findall(r'"op":(\d+),"what":"([a-z, ]*wrong)","addr":(\d+),"got":(\d+),"want":(\d+)', t)
        for op, what, addr, got, want in listed:
            op, addr, got, want = int(op), int(addr), int(got), int(want)
            print(f"  transfer {op:,}, address {addr}, {got} for {want}: {wrong_byte(seed, op, what, addr, got, want)}")
        if len(listed) != end["wrong"]:
            print(f"  {end['wrong'] - len(listed)} counted by the ESP32 without a line in the log")
        if runs and type(runs[-1].get("kind")) is int:
            by, was = {k: [0, 0, 0] for k in KINDS}, next(s for s in stats if s["ops"] > 0)
            blocks = re.findall(r'pico: (\{.*"soaked".*\})\n> stat\n(?:esp32: \{"ev".*\n)*'
                                r'esp32: (\{"job":"i2c","ready".*?\})', t)
            for r, s in ((json.loads(a), json.loads(b)) for a, b in blocks):
                k = by[r["kind"]]
                k[0], k[1], k[2] = k[0] + s["ops"] - was["ops"], k[1] + s["wrong"] - was["wrong"], max(k[2], s["most_us"])
                was = s
            for k, (ops, bad, most) in by.items():
                if not ops:
                    continue
                print(f"  {KINDS[k]}: {ops:,} transfers, {bad} wrong, at most {most} us from one end to the next")
            assert abs(sum(k[0] for k in by.values()) - end["ops"]) < 3000


if __name__ == "__main__":
    main()
