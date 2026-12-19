"""Bounded ISS experiment for the measured controller's SCL wait and timeout release."""

import argparse
import json
from pathlib import Path

import probe_bundles
from esciss import Machine
from escprobe import controller, emulate
from replay_measured_i2c import PROFILE, require

FIRST_STRETCH = 4992
LAST_STRETCH = 5008
RUN_LIMIT = 7000


def observe(image, profile, command_tick, stretch):
    """Hold SCL low after the second address clock starts. Never drive SDA."""
    scl = 1 << profile["controller_pins"]["SCL"]
    sda = 1 << profile["controller_pins"]["SDA"]
    active = False
    falls = 0
    was_low = False
    scl_released = None
    sda_released = None
    peer_released = None
    next_fall = None
    irq = None

    def peer(tick, out, oe):
        nonlocal active, falls, was_low, scl_released, sda_released, peer_released, next_fall
        drives = oe & ~out
        scl_low = bool(drives & scl)
        if scl_low and not was_low:
            falls += 1
            if falls == 2:
                active = True
            if scl_released is not None and next_fall is None:
                next_fall = tick
        if active and was_low and not scl_low and scl_released is None:
            require(drives & sda, "the controller should present a zero on the stretched bit")
            scl_released = tick
        if scl_released is not None and not drives & sda and sda_released is None:
            sda_released = tick
        if scl_released is not None and stretch is not None and tick >= scl_released + stretch:
            if peer_released is None:
                peer_released = tick
            active = False
        was_low = scl_low
        return 0xFF ^ ((drives & (scl | sda)) | (scl if active else 0))

    machine = Machine(image, board=peer, record=False)
    machine.run(command_tick, stop_when_idle=False)
    machine.host_rx_push(0, profile["mailbox_command"])
    for _ in range(RUN_LIMIT):
        machine.run(1, stop_when_idle=False)
        ctx = machine.ctx[0]
        if irq is None and ctx.irq_pending:
            require(ctx.irq_code == 0xEE, f"unexpected IRQ {ctx.irq_code}")
            irq = machine.now
        if next_fall is not None or (irq is not None and sda_released is not None):
            break
    require(scl_released is not None and ((irq is None) != (next_fall is None)),
            "expected one outcome at the stretched bit within the simulation budget")
    require(not machine.ff.valid and not machine.ctx[0].tx, "unexpected fault or mailbox reply")
    if irq is not None:
        require(sda_released is not None and sda_released >= irq,
                "controller did not release SDA within the run budget after reporting timeout")
    return {"command_tick": command_tick, "stretch_ticks_after_scl_release": stretch,
            "controller_scl_release_tick": scl_released, "peer_scl_release_tick": peer_released,
            "controller_sda_release_tick": sda_released, "next_controller_scl_fall_tick": next_fall,
            "irq_observed_at_tick": irq, "outcome": "timeout" if irq is not None else "continued"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="also save every input and observed result as JSON")
    args = parser.parse_args()
    profile = json.loads(PROFILE.read_bytes())
    window = emulate.window_from_console(probe_bundles.EMU_CONSOLE)
    require(controller.timing(window, fast_mode=True) == profile["controller_timing"], "reference timing changed")
    image, certificates = controller.checked_image(controller.source(window, fast_mode=True))
    results = []
    for tick in range(200, 204):
        rows = [observe(image, profile, tick, stretch) for stretch in range(FIRST_STRETCH, LAST_STRETCH + 1)]
        stuck = observe(image, profile, tick, None)
        require(stuck["outcome"] == "timeout" and stuck["peer_scl_release_tick"] is None,
                "a peer that keeps SCL low must time out")
        continued = [row["stretch_ticks_after_scl_release"] for row in rows if row["outcome"] == "continued"]
        require(continued and continued == list(range(FIRST_STRETCH, continued[-1] + 1))
                and continued[-1] < LAST_STRETCH, "sweep did not bracket one monotonic boundary")
        release = stuck["controller_sda_release_tick"] - stuck["irq_observed_at_tick"]
        print(f"command tick {tick}: last continued {continued[-1]}, first timeout {continued[-1] + 1}, "
              f"SDA released {release} ticks after IRQ with peer still holding SCL")
        results.extend(rows + [stuck])
    if args.out:
        result = {"controller_timing": profile["controller_timing"],
                  "certificate": [[c.ctx, c.status, c.min_lead] for c in certificates], "trials": results}
        args.out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"I²C timeout boundary PASS: {len(results)} bounded ISS trials")


if __name__ == "__main__":
    main()
