"""escert differential campaign (3.4), lockstep part: programs the
campaign (escert_diff.py) certified CHECKED, run on the RTL beside the ISS, every commit,
every pin and the final state compared, as test_cosim.py does. A CHECKED context's run on
the ISS is then also its run on the RTL, so the ISS's fault and lead measurements hold for
the RTL too. The ISA checker runs on every commit (ISA=yes, the default).

    make -s COCOTB_TEST_MODULES=test_escdiff ESCDIFF_KEYS=keys.json

ESCDIFF_KEYS is a JSON list of [gen, key, vals] (vals: the slack values of an rxr/wtp
program, or null), as escert_diff.py writes them. Generators: ci, cipair, lu, lub, corner,
rxr, rxrt, wtp, wtpt, fw (the bus-model cases, fwcase, run in test_cosim.py already).

Under Icarus a failed check of the ISA checker is printed and the test still passes
(isa_fail.py), so search the output: `make ... 2>&1 | tee escdiff.log`, then
`python3 -c "import sys, isa_fail; sys.exit(bool(isa_fail.failures(open('escdiff.log').read())))"`.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import cocotb
from cocotb.clock import Clock

from esciss import Machine
from esciss.machine import default_board
import escert_diff as ed
from test_cosim import compare, run_rtl


@cocotb.test()
async def test_escdiff_cases(dut):
    cocotb.start_soon(Clock(dut.clk, 40, unit="ns").start())
    keys = json.loads(Path(os.environ["ESCDIFF_KEYS"]).read_text())
    assert keys, "ESCDIFF_KEYS lists no program"
    out_dir = Path(os.environ.get("COSIM_OUT", "cosim_failures"))
    failures, commits, cycles = [], 0, 0
    for gen, key, vals in keys:
        c = ed.build(gen, key, vals)
        assert c is not None, f"{gen} {key} makes no program"
        name = f"{gen}{key}"
        base = c["board"] or default_board
        host_i = c["host"]() if c["host"] else None
        host_r = c["host"]() if c["host"] else None
        ev_i = c["events"]() if c["events"] else None
        ev_r = c["events"]() if c["events"] else None
        holder = {}

        def board(t, o, oe, base=base, host_i=host_i, ev_i=ev_i, holder=holder):
            if t >= 0:
                if host_i is not None:
                    host_i.step(t, None)
                if ev_i is not None:
                    ev_i.iss_cycle(holder["m"], t)
            return base(t, o, oe)
        m = Machine(c["image"], board=board, board_b=c["board_b"], half=c["half"])
        holder["m"] = m
        if host_i is not None:
            host_i.machine = m
        errs = []
        try:
            m.run(c["ticks"], stop_when_idle=c["stop_when_idle"])
        except AssertionError as e:
            errs.append(f"ISS assertion: {e} (at t={m.now})")
        n = len(m.pins)
        stopped = ev_r is not None and ev_r.stop_at is not None and ev_r.stop_at < n
        _, rtl_commits, rtl_pins, rtl_final = await run_rtl(
            dut, c["image"], base, n, host=host_r, board_b=c["board_b"], half=c["half"],
            events=ev_r, settle=8 if stopped else 0)
        errs += compare(name, c["image"], m, rtl_commits, rtl_pins, rtl_final, dut._log)
        if host_i is not None and host_i.received != host_r.received:
            errs.append(f"host mailbox results differ: ISS {host_i.received} RTL {host_r.received}")
        if ev_i is not None and ev_i.popped != ev_r.popped:
            errs.append(f"host TX pops differ: ISS {ev_i.popped[:4]} RTL {ev_r.popped[:4]}")
        if not m.commits:
            errs.append("nothing compared: the ISS committed no instruction")
        commits += len(m.commits)
        cycles += n
        if errs:
            failures.append(name)
            out_dir.mkdir(parents=True, exist_ok=True)
            (out_dir / f"{name}.asm").write_text(c["src"])
            (out_dir / f"{name}.txt").write_text("\n".join(errs))
            dut._log.error(f"[{name}] " + errs[0][:400])
    dut._log.info(f"escdiff: {len(keys)} programs, {commits} commits, {cycles} cycles, "
                  f"{len(failures)} mismatching {failures}")
    assert not failures, f"mismatching: {failures} (see {out_dir}/)"
