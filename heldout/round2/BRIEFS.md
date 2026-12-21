# Held-out round 2: the session briefs

Each protocol is written by two fresh sessions of an AI coding assistant, a model session and
then a firmware session ([`README.md`](README.md), Who writes). This file is what each is
given, fixed with the rules before the first protocol is started. The driver fills in the
protocol's name, its pool line and the role the chip plays, and gives the brief as written.

## Names

Each protocol's files are named after it (`sheets/NAME.md`, `cases/NAME.py`,
`sw/escmodels/NAME.py`, `handins/NAME.json`, `firmware/NAME.asm`):

| Batch | Pool | NAME | The chip plays |
| ---: | ---: | --- | --- |
| 1 | 2 | `i2s_tx` | transmitter |
| 1 | 3 | `sdi12_sensor` | sensor |
| 1 | 4 | `mdio_manager` | manager |
| 1 | 5 | `iso7816_reader` | reader |
| 2 | 7 | `hdlc` | sender and receiver |
| 2 | 8 | `smbus_host` | host |
| 2 | 10 | `dmx512_rx` | receiver |
| 2 | 11 | `midi_rx` | receiver |
| 3 | 12 | `tm1637` | controller |
| 3 | 13 | `hd44780` | controller |
| 3 | 15 | `ssi_master` | master |
| 3 | 17 | `knx_tx` | sender |
| 4 | 18 | `iolink_device` | device |
| 4 | 20 | `joybus_console` | console side |
| 4 | 22 | `rcmm_tx` | transmitter |
| 4 | 23 | `profibus_master` | master |

## For the driver

For each protocol, in pool order:

1. `python heldout/round2/harness.py copy model NAME OUT` makes the model session's copy.
   Open it on a machine that holds nothing else of the project, start a fresh session there,
   and give it the model brief below.
2. Put what it hands in into the repository: `heldout/round2/sheets/NAME.md`,
   `heldout/round2/cases/NAME.py` and `sw/escmodels/NAME.py`. Commit nothing yet.
3. `python heldout/round2/harness.py copy firmware NAME OUT` makes the firmware session's
   copy, with the sheet in it. The same again: its own machine, a fresh session, the firmware
   brief.
4. Put its hand-in into the repository: `firmware/NAME.asm` and `heldout/round2/handins/NAME.json`.
5. `python heldout/round2/harness.py check NAME --rtl --mutants --judge`, and keep its output
   with `results/NAME.json`.
6. Keep both sessions' transcripts and their logged times. They are the evidence for the hours.

A batch's results are published before the next batch's first copy is made.

## The model session's brief

> You are writing one half of a held-out test of Escapement, a chip that runs hardware
> protocols as firmware. The protocol is **POOL LINE**, and the chip plays the **ROLE**. You
> write the other end of the wire: a model of the device the chip talks to, and the cases that
> will judge the chip's program. Someone else, who will never see your model or your cases,
> writes the program afterwards from your interface sheet alone. `heldout/round2/README.md`
> in this folder gives the round's rules; read it first.
>
> **What you may read.** This folder, which is a stripped copy of the project, and the
> protocol's public specification. Nothing else of the project: no other folder, no
> repository, no search for its other files. Find the specification yourself. Use only public
> documents, and cite the title, revision and clause of every timing number you use. Where the
> official text is not public, say what you used instead.
>
> **What you write.** Three files:
>
> 1. `sw/escmodels/NAME.py`: the model. It is a `Device` (`sw/escmodels/board.py`): `step(t,
>    bus)` returns the pins it pulls low and drives high for tick `t`, from the bus level it
>    sees, and `errors()` lists every violation it saw. It takes the tick's length in ns, so
>    it can run at any chip clock. It plays the device as the specification allows it to
>    behave, including at its slowest and fastest. It fails loudly on any timing the
>    specification forbids the chip, and on any wrong bit. The other models in
>    `sw/escmodels/` show the conventions. Give it a self-test that drives it from a scripted
>    stand-in for the chip and checks that it catches a planted violation.
> 2. `heldout/round2/sheets/NAME.md`: the interface sheet, the only thing the program's writer
>    gets from you. It states:
>    - the pins, as bank A pin numbers 0 to 7, or bank B pins if a direction is fixed;
>    - the program's parameters as `.default` names, including `CLK_KHZ`, with the range of each;
>    - which context the program runs in, and the mailbox words between the host and the program,
>      in both directions, with their bit layout;
>    - what the program must do, in the specification's terms, and what it may leave out;
>    - what the model checks.
>
>    It does not tell the writer how to write the program.
> 3. `heldout/round2/cases/NAME.py`: the cases.
>    - It sets `PROGRAM = "NAME.asm"` and
>      `CASES = {"NAME_case": (equ, ticks, factory), ...}`, one case to a line.
>    - `equ` is a dict of the program's parameters, as the sheet names them, `ticks` is the run's
>      length in chip ticks, and `factory()` returns `(board, host, check)`.
>    - `board` is `Board(model, host)` (`sw/escmodels/board.py`), and `host` is a `HostScript`
>      or `HostFeed` (`sw/escmodels/host.py`).
>    - `check(board, host)` returns a list of error strings, empty when the program did what the
>      host asked. It includes the model's and the board's `errors()`.
>    - Import your model as `from escmodels.NAME import ...`.
>
>    Cover the normal exchanges at two or more clocks, the device at its slowest and fastest
>    timing, and every error the specification requires the chip to handle. A harness adds two
>    controls to every case, and the case's check must catch them: one bit wrong on the
>    busiest line for one pulse, and the device shown the chip at half or at twice its speed.
>    A check that misses them fails the round.
>
> **Rules.** Do not write the program, and do not guess at one. Do not commit, push or publish
> anything. Log the time you start and stop each stretch of work. When you are done, list the
> three files, the specification you used, and anything in the protocol the sheet leaves out,
> and why.

## The firmware session's brief

> You are writing one half of a held-out test of Escapement, a chip that runs hardware
> protocols as firmware. The protocol is **POOL LINE**, and the chip plays the **ROLE**. You
> write its program. Someone else has written a model of the device on the other end, and the
> cases that will judge your program; you will not see either. What you have from them is
> `heldout/round2/sheets/NAME.md`, the interface sheet. `heldout/round2/README.md` gives the
> round's rules; read it first.
>
> **What you may read.** This folder, which is a stripped copy of the project, and the
> protocol's public specification. Nothing else of the project: no other folder, no
> repository, no search for its other files. Find the specification yourself. Use only public
> documents, and cite the title, revision and clause of every timing number you use.
>
> **Where to start.** `docs/14-FIRMWARE-GUIDE.md`, `docs/02-ISA.md` and `docs/11-SEMANTICS.md`,
> and, if the protocol needs them, `docs/19-LINE-UNIT.md`, `docs/22-BUS-MONITOR.md` and
> `docs/13-TAPE-AND-DIGEST.md`. The assembler is `python -m escasm` and the certificate
> checker is `python -m escert` (run both from `sw/`), and the simulator is `sw/esciss`.
>
> **What you write.** Two files:
>
> 1. `firmware/NAME.asm`: the program.
>    - It takes its clock as `.default CLK_KHZ` and its other parameters as the sheet names
>      them, with `.default`.
>    - Its header says what it does, its pins, its clock, its mailbox words, the specification
>      and clause behind each timing number, and "held-out round 2, written DATE on BASE"; the
>      base is the commit at the top of `COPY-MANIFEST.txt`.
> 2. `heldout/round2/handins/NAME.json`: `{"program": "NAME.asm", "builds": [{...}, ...]}`.
>    Each build is a set of parameter values at which `escert` must say CHECKED for every
>    context.
>
> You may test on the simulator with stand-ins of your own, built from
> `sw/escmodels/board.py` and `host.py`. Hand in only the two files.
>
> **Rules.** You hand in once; a failure is published as a failure. Do not change the
> assembler, the simulator, `escert` or the documents. If one of them seems wrong, stop and
> tell the driver. If the protocol does not fit the chip (words, rate, pins, an instruction or
> unit it lacks), stop when you know why and hand in that finding: it is a result. Do not
> commit, push or publish anything. Log the time you start and stop each stretch of work. When
> you are done, list the two files, the specification you used, and what the program leaves
> out, and why.
