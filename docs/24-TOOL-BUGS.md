# Tool bugs

Faults in the tools that build and check version 4.0 that we have met and still guard against. The state upstream is
that of 27 December 2026. [Toolchain](05-TOOLCHAIN.md#versions) has all versions; those that matter here are OpenROAD
26.4.post5 inside LibreLane 3.1.0, Icarus Verilog 13.0, and Yosys 0.69 with SBY from the OSS CAD Suite of 4 October
2026, which runs the proofs.

| Tool | Fault | How it shows | What we do | Upstream |
| --- | --- | --- | --- | --- |
| OpenROAD, global placement | [Timing-driven placement crashes](#timing-driven-global-placement-crashes-openroad-11977) | The build stops | Keep repair off the memories' input nets; CI builds again | [#11977](https://github.com/The-OpenROAD-Project/OpenROAD/issues/11977), open |
| OpenROAD, setup repair | [A net becomes a long chain of buffers](#setup-repair-builds-a-buffer-chain) | Setup fails after routing | No rebuffering in that step | No report found |
| LibreLane 3.1.0 | [Its power report fails with more than one corner](#two-power-reports-that-fail) | The build stops with STA-0103 | Name the corner | No report found; the same in 3.1.1 |
| OpenROAD, `report_power` | [`-highest_power_instances` calls a command that does not exist](#two-power-reports-that-fail) | The command fails | Call the function behind it | Corrected in OpenSTA; open for OpenROAD's copy, [#567](https://github.com/The-OpenROAD-Project/OpenSTA/pull/567) |
| Icarus Verilog, `$sdf_annotate` | [It stops reading a delay file and goes on](#sdf-annotation-in-icarus-verilog), and five smaller gaps | A message in the log of a run that can pass | Rewrite copies of the files; account for every message | Linked at each gap |
| `yosys-smtbmc` | [A failed induction ends as an error](#the-witness-of-a-failed-induction) | ERROR in place of UNKNOWN | Judge planted bugs by the log | [#6531](https://github.com/YosysHQ/yosys/issues/6531), corrected in Yosys 0.72 |

Only the Icarus fault can pass unnoticed: a test can succeed on a netlist that has lost most of its delays. The others
stop the run or fail a later check. The placement crash comes from reading freed memory, so it could in principle also
return a believable delay. That would only steer the placement; timing, LVS and the [netlist
proof](04-VERIFICATION.md#rtl-to-netlist-equivalence) judge the finished layout without it.

## Timing-driven global placement crashes (OpenROAD #11977)

During placement OpenROAD repairs nets and inserts buffers, then goes on placing. The resizer can follow a record of a
timing path that its own buffers have just made invalid. If that memory has been used again, OpenROAD crashes in
`sta::Path::vertex`, below `rsz::Rebuffer::fullyRebuffer`. If not, it reads a delay of about 10³⁵ and stops with
`RSZ-1008`. One input gave us both endings.

The issue names a `set_max_delay -ignore_clock_latency` constraint as the trigger. We have none. What set it off here
was repair being free to rebuffer the nets into the two memories. These are runs of global placement alone, from one
saved state, with the OpenROAD of February 2026 that version 3 used:

| Variant | Crashes |
| --- | --- |
| Our settings, which keep repair away from those nets (`RSZ_DONT_TOUCH_RX`) | 0 of 8 |
| The same with the sign-off constraints, or with one thread | 0 of 8 each |
| Repair free to rebuffer every net | 8 of 8, two of them as `RSZ-1008` |
| That with the sign-off constraints | 3 of 4 |
| That with one thread | 4 of 4 |

One thread crashes every time, so the fault needs no race. The nets were already out of repair's reach for another
reason: each memory input has [a buffer of its own](03-PHYSICAL-DESIGN.md#the-memories) that must stay. With these
settings a whole build still crashed now and then. Three CI builds of the same sources agreed to the last printed
digit up to the first repair, which inserted the same 4,365 buffers in each; then one went on and two crashed. The
input does not decide it there, so building again helps. The CI job looks into the placement log and, only for this
crash, builds up to three times ([`gds_retry.sh`](../scripts/gds_retry.sh)). The current version has not crashed so
far. From the placement state of version 4.0's layout, eight runs with repair free to rebuffer every net, four of them
with one thread, ended with the same netlist to the byte. We keep both measures while the issue is open.

[OpenSTA #398](https://github.com/The-OpenROAD-Project/OpenSTA/issues/398), open, is an access out of bounds in the
same chain of calls, on another design with a memory of this foundry.

## Setup repair builds a buffer chain

After the clock tree, `repair_timing` sizes cells, swaps pins, clones gates and rebuffers nets until every path has
its margin. On one layout of version 3.2 it put 97 buffers in series on one net, a data bit of the tape memory. Each
drove the next and two or three of the net's loads, for 11.7 ns in all, inside a patch of 50 × 70 µm. Its own report
ended with no path short of the margin. After routing, setup failed by 1.13 ns at the slow corner.

Rebuffering is off in that step (`PL_RESIZER_SETUP_BUFFERING`), and the same source then met its period
([D-77](history/DECISIONS.md)). The other repairs still run there, and the setup repair after global routing may
rebuffer: it times estimated routes in place of placement distances. Version 4.0's layout met its timing with that on.
The current OpenROAD still builds the chain: with rebuffering on in the earlier step, version 4.0 got 49 buffers in
series on a net with two loads.

## Two power reports that fail

**In the flow.** LibreLane's timing script names no corner in its commands, because sign-off starts one process per
corner ([#1081](https://github.com/librelane/librelane/pull/1081)). During placement and routing we load all three
into one process, and the script's plain `report_power` then stops the build with STA-0103. The script sources a file
of ours before that line. There [`sta_scene.tcl`](../src/sta_scene.tcl) wraps the command and adds `-scene` with the
corner the script has chosen, which is also right when only one is loaded.

**In our own.** `report_power -highest_power_instances` calls `highest_power_instances`, which this build does not
have. [`power_vcd.tcl`](../scripts/power_vcd.tcl) calls `sta::report_power_highest_insts` in its place, as the
[correction in OpenSTA](https://github.com/parallaxsw/OpenSTA/pull/628) of 23 December does. The rest of the report is
not affected.

## SDF annotation in Icarus Verilog

The chip tests also run on the netlist with its extracted delays. OpenSTA writes them as SDF, and Icarus reads six
things in such a file differently. [`sdf_prep.py`](../test/sdf_prep.py) changes copies of the netlist and the file to
suit it. Its self-test simulates a small design, checks that each delay arrives at its time, and fails if any of the
script's steps is left out.

- **Bits of a bus** ([#509](https://github.com/steveicarus/iverilog/issues/509), open). OpenSTA writes a delay for
  each bit of a memory's data bus, and Icarus takes only the whole bus. At the first such entry its parser gives up,
  prints "Too many errors", and the *simulation starts with the rest of the file unread*. On version 2's layout that
  left 5,856 of the file's 67,586 cell entries without effect, both memories among them. The bits become one entry
  with the smallest minimum and the largest typical and maximum delay.
- **Names with dots.** The flattened netlist keeps the RTL's path as the name of some cells. Icarus splits such a name
  at every dot, finds nothing and aborts. The cells are renamed in both files; nets and connections stay. A
  [correction](https://github.com/steveicarus/iverilog/pull/1694) was merged in November and is in no release.
- **Timing checks** ([#945](https://github.com/steveicarus/iverilog/issues/945), open) are not supported and are taken
  out. Static timing covers setup and hold.
- **Empty typical values.** OpenSTA gives voltage and temperature as a minimum and a maximum. Icarus asks for the
  typical one and reports an error, so it is filled in. The delays themselves have all three.
- **Wire delays** ([#746](https://github.com/steveicarus/iverilog/issues/746), open) need the option `-ginterconnect`
  beside `-gspecify`, which cell delays need.
- **An output behind an `assign`.** Where the netlist connects a port through an `assign`, the last piece of wire gets
  no delay. Version 4.0's netlist has one such port, `uio_out[3]`, and what is lost there is 4 ps.

After a run [`sdf_audit.py`](../test/sdf_audit.py) looks up every SDF error and warning Icarus printed and fails for
any that is not of the last kind.

## The witness of a failed induction

When an induction step fails, SBY asks `yosys-smtbmc` for a witness. Some one-bit registers are Booleans in the model,
and the witness writer asks for them as bit vectors, with or without `--unroll`. Yices refuses, the pipe breaks, and
the task ends as ERROR instead of UNKNOWN. The waveform is written before the witness and survives; the witness keeps
only its header. A proof that holds asks for no witness, so none is affected. For planted bugs it matters: one that
has to fail in the induction step is judged by [the assertion in the log](04-VERIFICATION.md#proofs-that-can-fail) and
not by the task's result. We ran the example of the report on both versions: 0.69 stops with the error, and 0.72
writes the witness and ends normally.

## Gone with the current versions

- **A clock gate without its clock**, [#9816](https://github.com/The-OpenROAD-Project/OpenROAD/issues/9816). When the
  banks of two clock gates had the same centre, clock-tree synthesis moved both gates there and connected only one.
  The flow stopped at the open pin, and another placement density was the way out ([D-45](history/DECISIONS.md)). The
  OpenROAD we use now has the correction of March. A [second
  one](https://github.com/The-OpenROAD-Project/OpenROAD/commit/783a3a262d8c3e8d5c89da76a557c050243a6903), for cells
  that share a point before the clock tree is built, is newer than our version; a legal placement has no such cells.
- **Repair that saw one corner.** Slew was repaired at the corner defined first, which in LibreLane is the fast one,
  while slew at the slow one is more than twice as large. Version 3.0 kept 15 pins over the slew limit at the slow
  corner because of it. The current OpenROAD goes through every corner: on version 4.0 it finds the same 207 slew
  violations with all three loaded as with the slow one alone, where the fast one alone shows none. The buffer before
  each memory input and the tighter limits that made up for it are still in place.
- **One thread instead of all**, LibreLane [#1039](https://github.com/librelane/librelane/issues/1039). An unset
  thread count reached OpenROAD as `-threads None`, and it fell back to one.
- **Unknown values from the cell models.** Icarus 12, which Ubuntu ships, gives X on the process's standard cells,
  where 13 does not. The mutation campaign on version 1.4 counted those failures as bugs found. Since then each suite
  has to pass on the unchanged design first, and the [setup script](05-TOOLCHAIN.md) builds version 13.

The memories' LEF is not a tool, but the current OpenROAD tripped over it. It blocks Metal4 between the memory's two
supplies, where the macro has none, and OpenROAD reported our supply stripes there as shorts. [We give the flow a copy
without those blockages](03-PHYSICAL-DESIGN.md#checks-switched-off-or-replaced).

We have reported none of these ourselves.
