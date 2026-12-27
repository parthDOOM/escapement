"""Judge the bench's replay bundles against the model, after the run (on a PC).

A program that neither halts nor settles into a repeating pattern has no prediction the Pico
can hold (make_bundle.py, NO_PREDICT). The bench runs it, stops it, and records in
proof.json what the chip then holds (bringup.py, kind "replay"): the execution digest, every
context's state, PC and r0-r5, the pins read just before the STOP, the first fault and its
tick, and the window of ticks in which the STOP landed.

This script runs the model from the start of the same image to the point where its digest
equals the chip's. Every commit and every pin change folds into the digest (11-SEMANTICS
§10.1), so the digest and the architectural state stay constant between two such edges, and
a 32-bit digest names the stretch in which the chip stopped. There it compares the record:
the stretch must overlap the STOP's window, the contexts (RUNNING read as HALTED, as STOP
leaves them) and their registers must be the model's, the first fault and its tick must be the
model's, and the pins must be the level the model drove at some tick between read_ticks
before the stretch and its end.

    python sw/rp2350/replay_check.py PROOF.json BUNDLE_DIR [--out replay.log]

Exit status 0 when every replay record matches; the lines it prints have bringup.py's form,
with kind "replay".
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import deque
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import make_bundle  # noqa: E402
from esciss import Machine  # noqa: E402
from esciss.machine import RUNNING, default_board  # noqa: E402
from escasm import assemble, assemble_file  # noqa: E402

HALTED = 2


def image_of(name: str, b: dict):
    """The firmware image a bundle was built from, checked against the bundle's words."""
    fw = make_bundle.ROOT / "firmware" / name
    stem = name[:-5] if name.endswith(".json") else None
    if stem in make_bundle.VARIANTS:
        f, overrides = make_bundle.VARIANTS[stem]
        src = "".join(f".equ {Path(f).stem}.{k}, {v}\n" for k, v in overrides.items())
        image = assemble(src + f'.include "{f}"\n', base_dir=fw.parent, name=f)
    else:
        image = assemble_file(fw)
    used = [i for i, w in enumerate(image.words) if w]
    words = image.words[: (max(used) + 1) if used else 0]
    tape = {str(a): image.tape[a] for a in image.tape_used}
    if words != b["words"] or tape != b["tape"]:
        raise SystemExit(f"{name}: the bundle's image is not firmware/{name} as assembled now")
    return image


def compare(rec: dict, snap: dict, levels: list) -> list:
    """The differences between the chip's record and the model at one stretch."""
    diffs = []
    for k in range(4):
        c, s = rec["ctx"][k], snap["ctx"][k]
        st = HALTED if s[0] == RUNNING else s[0]
        if c[0] != st:
            diffs.append(f"ctx {k} state {c[0]}, model {st}")
        if c[1] != s[1]:
            diffs.append(f"ctx {k} PC 0x{c[1]:02x}, model 0x{s[1]:02x}")
        for r in range(len(c) - 2):           # r0 to r5; a record from before 4.0 has r0 to r3
            if c[2 + r] != s[2 + r]:
                diffs.append(f"ctx {k} r{r} 0x{c[2 + r]:08x}, model 0x{s[2 + r]:08x}")
    if rec["first_fault"] != snap["first_fault"]:
        diffs.append(f"first fault 0x{rec['first_fault']:08x}, model 0x{snap['first_fault']:08x}")
    elif snap["first_fault"] >> 31 and rec["fault_tick"] != snap["fault_tick"]:
        diffs.append(f"fault tick {rec['fault_tick']}, model {snap['fault_tick']}")
    if rec["uio"] not in levels + [snap["uio"]]:
        diffs.append(f"pins {rec['uio']:08b}, model {' or '.join(f'{u:08b}' for u in levels)}")
    return diffs


def check(name: str, image, rec: dict) -> tuple[bool, str]:
    """Run the model to ticks_hi and compare the record at every stretch of ticks in which
    the model's digest is the chip's and that overlaps the STOP's window.

    A 32-bit digest can meet the chip's by chance earlier in the run: on 3 December
    vga_pong's model held the chip's digest for three ticks at tick 201,997, long before the
    STOP (tick 990,668 at the earliest), and again from tick 1,055,605, where the record
    matched. So the window decides which stretch is the chip's, and a stretch outside it is
    reported, not judged."""
    m = Machine(image)
    target, lo, hi, back = rec["digest"], rec["ticks_lo"], rec["ticks_hi"], rec["read_ticks"]
    pins = deque()                            # (tick, uio) for the last `back` ticks and on
    stretches, cur = [], None                 # [t_a, t_b, snapshot, pin levels up to t_a]
    while m.now <= hi:
        u = default_board(m.now, *m.outputs())
        if not pins or pins[-1][1] != u:
            pins.append((m.now, u))
        while len(pins) > 1 and pins[1][0] < m.now - back:
            pins.popleft()
        if m.dg == target and cur is None:
            cur = [m.now, None, make_bundle.snapshot(m), [v for _, v in pins]]
        elif m.dg != target and cur is not None:
            cur[1] = m.now
            stretches.append(cur)
            cur = None
        m.run(1, stop_when_idle=False)
    if cur is not None:
        cur[1] = m.now
        stretches.append(cur)
    if not stretches:
        return False, (f"digest 0x{target:08x} not reached by the model up to tick {hi} "
                       f"(the STOP landed between ticks {lo} and {hi})")
    inside = [x for x in stretches if x[1] >= lo]
    outside = len(stretches) - len(inside)
    if not inside:
        return False, (f"the model leaves digest 0x{target:08x} at tick {stretches[-1][1]}, before "
                       f"the STOP could have landed (tick {lo} at the earliest)")
    note = (f" (and by chance at {outside} earlier stretch{'es' if outside > 1 else ''}, "
            f"from tick {stretches[0][0]}, outside the STOP window)") if outside else ""
    for t_a, t_b, snap, levels in inside:
        if not compare(rec, snap, levels):
            return True, f"digest 0x{target:08x} = model at tick {t_a}{note}"
    t_a, t_b, snap, levels = inside[-1]
    return False, f"at tick {t_a}: " + "; ".join(compare(rec, snap, levels)) + note


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="replay_check", description=__doc__.splitlines()[0])
    ap.add_argument("proof")
    ap.add_argument("bundles")
    ap.add_argument("--out", help="also write the lines to this file")
    ap.add_argument("--proof-out", help="write PROOF with each replay record's verdict "
                    "(digest_ok, replay_checked) for test/cosim/proof_table.py --board")
    a = ap.parse_args(argv)
    proof = json.loads(Path(a.proof).read_text())
    lines, bad, n = [], [], 0
    for name, p in proof.items():
        if "replay" not in p:
            continue
        n += 1
        bf = Path(a.bundles) / ((name[:-4] if name.endswith(".asm") else name[:-5]) + ".json")
        b = json.loads(bf.read_text())
        ok, detail = check(name, image_of(name, b), p["replay"])
        leads = []
        for k, status, lb in b.get("cert", []):
            ml = p["tele"][k] >> 16
            if lb is not None:
                leads.append("%d:%s (cert %d)" % (k, "none" if ml == 0xFFFF else ml, lb))
        line = "    %-22s %-6s %s  %s%s" % (name, "replay", "ok  " if ok else "FAIL", detail,
                                         ("; min lead " + ", ".join(leads)) if leads else "")
        print(line)
        lines.append(line)
        if not ok:
            bad.append(name)
        p["digest_ok"], p["replay_checked"] = ok, True
    summary = (f"replay check: {n - len(bad)} of {n} recorded firmware match the model"
               + (f"; differ: {', '.join(bad)}" if bad else ""))
    print(summary)
    if a.out:
        Path(a.out).write_text("\n".join(lines + [summary]) + "\n", newline="\n")
    if a.proof_out:
        Path(a.proof_out).write_text(json.dumps(proof), newline="\n")
    return 1 if bad or not n else 0


if __name__ == "__main__":
    sys.exit(main())
