"""A host dies while it replaces a program, and another one finishes the job: python scripts/interrupted.py [--json FILE]

The case is the third and fourth step of scripts/repair.py: one copy of `i2c_eeprom` serves an I2C controller, and the
host writes the corrected program over the faulty one in the other copy, starts it, watches it and gives it the pins.
Here the host's last frame is each one in turn, and in a frame that writes the program each word, half a word included.
Then comes a host that knows only the certified image. It takes back a swap that may be waiting, reads which copy
drives, writes the whole page of the other one, starts it until the two agree, and swaps. After that the driver is
stopped without warning, so the pins go back once more.

The second part stops the driver at random moments and measures how long the restored copy is away. The controller's
transfers have to be right throughout. The chip is the simulator; `run.py cuts` in fpga/esp32 does this on the FPGA."""
from __future__ import annotations

import argparse
import json
import random
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from repair import OLD, REPO, Chip, Controller, LooseWires, ms, summary  # noqa: E402
from escasm import assemble, assemble_file  # noqa: E402
from eschost import Host  # noqa: E402
from eschost.live import plan_restore, plan_update, with_understudy  # noqa: E402

FIXED = assemble_file(REPO / "firmware" / "i2c_eeprom.asm")
FIRST, LAST = with_understudy(assemble(OLD), 1, FIXED), with_understudy(FIXED, 1)
WRITE, SCK = 0x10, 3
TRANSFERS = 3                                       # one address, and all that hangs on it


class Gone(Exception):
    """The host is no more."""


class Link:
    """The chip's SPI port for a host that lives for `frames` frames and `words` and a half of the next, if that writes."""

    def __init__(self, chip, frames=None, words=None):
        self.chip, self.frames, self.words, self.log = chip, frames, words, []

    def __call__(self, tx):
        if self.frames == len(self.log):
            if self.words is not None:
                self.chip(tx[:2 + 4 * self.words + 2])
            raise Gone
        self.log.append((tx[0], (len(tx) - 2) // 4 if tx[0] == WRITE else 0))
        return self.chip(tx)


def serve(chip, ctl, n=TRANSFERS):
    goal = len(ctl.results) + n
    while len(ctl.results) < goal:
        chip.run(500)


def install(host, chip, ctl, idle, runs, swap=True):
    """The program into the copy that does not drive, started until it is in step; then the pins. The starts it took."""
    for starts in range(1, 21):
        host.reload(idle, runs, paged=True)
        runs = []
        serve(chip, ctl)
        host.pair_watch(0)
        serve(chip, ctl)
        if not host.pair_state(0)["differ"]:
            if swap:
                assert host.pair_swap(0, 512, driver=1 - idle) == idle
            return starts
    raise AssertionError("the copies do not get into step")


def restore(host, chip, ctl, swap=True):
    """What a host does that finds the chip running and knows nothing else but the image."""
    assert host.status()["running"]
    host.clear_err()
    host.ctx_swap(0, 0, True)                       # a swap that was asked for and still waits is taken back
    idle = 1 - host.pair_state(0)["driver"]
    return idle, install(host, chip, ctl, idle, plan_restore(LAST, idle), swap)


def begin(seed, image=FIRST, driver=1):
    ctl = Controller(seed)
    chip = Chip(image, ctl, LooseWires(seed), sck=SCK)
    host = Host(chip)
    if driver:
        assert host.pair_swap(0, 64) == 1
    host.pair_watch(0)
    serve(chip, ctl)
    return ctl, chip


def cut(frames, words, seed=1):
    ctl, chip = begin(seed)
    link = Link(chip, frames, words)
    try:
        install(Host(link), chip, ctl, 0, plan_update(FIRST, LAST, 0))
    except Gone:
        pass
    left = Host(chip).pair_state(0)
    serve(chip, ctl, 2)                             # nobody is there, and the memory is served
    host = Host(chip)
    idle, starts = restore(host, chip, ctl)
    now = host.pair_state(0)
    host.ctx_stop(1 << idle)                        # the copy that was just restored: the other one takes over again
    serve(chip, ctl)
    after = host.pair_state(0)
    bad, page = ctl.wrong(), chip.m.imem[256 * idle:256 * idle + 256]
    return {"frames": frames, "words": words, "driver_found": left["driver"], "live_found": left["live"],
            "restored": idle, "starts": starts, "wrong": len(bad), **{k: v for k, v in summary(ctl).items() if k != "wrong"},
            "page_right": list(page) == list(LAST.words[256 * idle:256 * idle + 256]),
            "swapped": now["driver"] == idle, "driver_at_the_end_right": after["driver"] == 1 - idle, "sent": link.log}


def stops(seed, rounds=3):
    """The driver is stopped at a random moment; the time until the copy put in its place is in step again."""
    ctl, chip = begin(seed, LAST, 0)
    host, rng, away, starts = Host(chip), random.Random(seed), [], []
    for _ in range(rounds):
        chip.run(rng.randrange(9000))
        driver = host.pair_state(0)["driver"]
        host.ctx_stop(1 << driver)
        t = chip.now
        idle, n = restore(host, chip, ctl, swap=False)
        assert idle == driver
        away.append(ms(chip.now - t))
        starts.append(n)
    serve(chip, ctl)
    return {"seed": seed, "stops": rounds, "away_ms": away, "starts": starts, **summary(ctl)}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--json")
    ap.add_argument("--jobs", type=int)
    a = ap.parse_args()
    whole = cut(None, None)
    log = whole.pop("sent")
    cuts = [(n, None) for n in range(len(log))] + [(n, w) for n, (c, k) in enumerate(log) if c == WRITE for w in range(k)]
    with ProcessPoolExecutor(a.jobs) as pool:
        done, hit = [pool.submit(cut, n, w) for n, w in cuts], [pool.submit(stops, s) for s in range(1, 17)]
        done, hit = [j.result() for j in done], [j.result() for j in hit]
    for r in done:
        r.pop("sent")
    good = [r for r in done if not r["wrong"] and r["page_right"] and r["swapped"] and r["driver_at_the_end_right"]]
    away = [t for r in hit for t in r["away_ms"]]
    print(f"the installation: {len(log)} frames, {sum(k for _, k in log)} words of program")
    print(f"cut off at {len(cuts)} places: {len(good)} finished by the next host, "
          f"{sum(r['transfers'] for r in done)} transfers, {sum(r['wrong'] for r in done)} wrong")
    print(f"  copies the next host found running: both in {sum(len(r['live_found']) == 2 for r in done)}, one in "
          f"{sum(len(r['live_found']) == 1 for r in done)}; the new one already drove in {sum(not r['driver_found'] for r in done)}")
    print(f"  longest from the end of a transfer to the end of the next: {max(r['longest_between_ends_us'] for r in done)} us, "
          f"and {whole['longest_between_ends_us']} us in the update that nobody cut")
    print(f"the driver stopped {len(away)} times: {sum(r['transfers'] for r in hit)} transfers, {sum(r['wrong'] for r in hit)} "
          f"wrong; its page written and the copy in step again after {min(away)} to {max(away)} ms, "
          f"{max(max(r['starts']) for r in hit)} starts at most")
    if a.json:
        Path(a.json).write_text(json.dumps({"whole": whole, "cuts": done, "stops": hit}, indent=1) + "\n", encoding="utf-8",
                                newline="\n")
    ok = len(good) == len(cuts) and not any(r["wrong"] for r in hit)
    print("PASS" if ok else "FAIL")
    return not ok


if __name__ == "__main__":
    sys.exit(main())
