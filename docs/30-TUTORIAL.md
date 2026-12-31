# Tutorial

This page teaches the chip a protocol that nobody has written for it. You write the program, have its timing certified,
watch its pin in a simulator, load it into the chip's own design and compare the two. Then you stop the program in
the middle of a byte and see a second copy finish it, and ask for more speed than the chip has.

The protocol is made up for this page. It sends one byte down one wire, as pulses:

![The byte 0xA5 as pulses](img/tutorial-pulse.svg)

The line goes low for 1 µs, and a pulse of 4 µs then says that a byte is coming. Its eight bits follow, the most
significant first. Each starts with 1 µs low. The pulse after it is 1 µs long for a 0 and 2 µs for a 1. The byte here
is 0xA5.

[Set up](#1-set-up) · [Write](#2-write-the-program) · [Assemble](#3-assemble-it) · [Certify](#4-certify-it) ·
[Simulate](#5-simulate-it) · [Edit](#6-edit-it) · [Load](#7-load-it-into-the-chip) · [On a board](#8-on-a-board) ·
[Stop it halfway](#9-stop-it-halfway) · [Too fast](#10-ask-for-too-much) · [If a step fails](#if-a-step-fails) ·
[Your own](#a-protocol-of-your-own)

## 1. Set up

**In the browser.** With a GitHub account, open the [repository](https://github.com/parthDOOM/escapement), press
*Code*, then *Codespaces*, then *Create codespace*. An editor opens with a terminal at the bottom, and every tool on
this page is already there. The first start builds them, which takes several minutes.

**On your own computer.** Every step but 7 works on Windows, macOS and Linux.

1. Install [Python](https://www.python.org/downloads/), version 3.10 or later. On Windows, tick *Add python.exe to
   PATH* in the installer.
2. On the repository's page press *Code*, then *Download ZIP*, and unpack it.
3. Open a terminal in the unpacked folder, the one that contains `README.md`.
4. Install the one package that the tools use:

```sh
python -m pip install pyyaml
```

If the terminal does not know `python`, use `python3` in its place on this whole page.

For both ways, make a folder for your files and go into `sw`, where the tools are. The commands up to step 6 are typed
there.

```sh
mkdir mine
cd sw
```

## 2. Write the program

Save this as `pulse.asm` in the folder `mine`:

```asm
; One byte as pulses on pin 0: a 4 us start pulse, then eight bits, most significant first.
; A bit is 1 us low, then high for 1 us (a 0) or 2 us (a 1).

.equ US, 25                       ; ticks in a microsecond, at 25 MHz
.equ OUT, 1                       ; pin 0, as a mask with one bit per pin

.entry 0, start                   ; context 0 begins at the label "start"
.own   0, 0                       ; pin 0 belongs to context 0

start:
    ADDT  16                      ; the first deadline: tick 16
    EMIT  OUT, 0, OUT             ; low
    ADDT  US
    EMIT  OUT, OUT, OUT           ; high: the start pulse
    ADDT  4 * US
    MOVHI r0, 0xA500              ; the byte, in the top eight bits of r0
    LDLC  8                       ; eight times round the loop
bit:
    EMIT  OUT, 0, OUT             ; low
    ADDT  US
    EMIT  OUT, OUT, OUT           ; high
    ADDT  US
    SHL   r0, 1                   ; take the next bit off the top of r0
    JNC   zero                    ; a 0: the pulse ends here
    ADDT  US                      ; a 1: the pulse is 1 us longer
zero:
    DJNZ  bit                     ; back to "bit" until eight are done
    EMIT  OUT, 0, OUT             ; low, the end of the last pulse
    HALT
```

The chip counts time in **ticks**. Its clock runs at 25 MHz here, so a tick is 40 ns, 25 of them make a microsecond,
and an instruction takes four. Four programs can run side by side, each in its own **context**. This one uses context
0.

A program on most chips sets a pin when it gets there. Here it says *when* the pin is to change, and the chip does it
on that tick:

- `ADDT` moves the **deadline** forward. The deadline is a tick, kept in a register called `tmr`, and starts at 0.
- `EMIT` queues a change for the deadline. Its three values are masks: which pins, their new levels, and which of them
  the chip drives. Pin 0 is bit 0, so it is 1 in a mask; pin 1 would be 2 and pin 2 would be 4. `.own` takes the
  number of the pin. The program goes on at once and the pin changes later, so uneven steps in the program do not show
  on the pin as long as it stays ahead. The queue holds four changes. When it is full, `EMIT` waits for room.

So the start pulse is two `EMIT`s whose deadlines are `4 * US` apart, 100 ticks. The rest is the loop:

- `MOVHI r0, 0xA500` fills the upper half of the 32-bit register `r0`, so the byte's first bit is at the very top.
- `SHL r0, 1` shifts `r0` left by one. The bit that falls out goes into a flag, C.
- `JNC zero` jumps to `zero` if C is 0. If C is 1, the program goes on to the extra `ADDT US`.
- `LDLC 8` sets a counter, and `DJNZ bit` takes one from it and jumps back until it reaches 0.

## 3. Assemble it

The assembler turns the text into the numbers that the chip reads:

```text
$ python -m escasm ../mine/pulse.asm -l
../mine/pulse.asm: 17 words -> ../mine/pulse.json
  0  22000010  ADDT  16                      ; the first deadline: tick 16
  1  28010001  EMIT  OUT, 0, OUT             ; low
  2  22000019  ADDT  US
  ...
 16  02000000  HALT
```

You type what follows the `$`; `...` stands for lines left out here. Each instruction is one 32-bit word. The number
before it is its address, and the later steps name instructions by it. The result is in `mine/pulse.json`.

## 4. Certify it

```text
$ python -m escert ../mine/pulse.asm
ctx 0: CHECKED, min_lead >= 9 (36 event sites, 127 states)
```

A change has to be in the queue before its deadline. `escert` follows every path that the program can take and works
out how early each change gets there. CHECKED means that all of them are always on time, and `min_lead >= 9` that the
closest one is 9 ticks early or more. This holds for every byte you could put into `r0`, because `escert` takes both
ways at every branch it cannot decide.

The other two answers are REFUTED, which means that `escert` has found a run in which a change comes too late, and
NOT_PROVEN, which means that it can neither rule such a run out nor find one. Step 10 produces both.

## 5. Simulate it

```text
$ python -m esciss ../mine/pulse.json --ticks 3000 --trace ../mine/trace.jsonl
run cycles: 645 (last t = 644), 0.02 s
commits: 161 (C 69, W 92, F 0)
ctx0: HALTED   pc= 16 r0=0x00000000 ... min_lead=9 max_occ=4 wait_full=62 irq=0:0
...
first fault: none
```

The simulator does what the chip does on every tick. The program took 645 ticks, about 26 µs. Its closest change was 9
ticks early, as `escert` had promised. That was the first one, queued on tick 7 for tick 16, and the `ADDT 16` at the
top is there to give it that time. After it the program was well ahead of the pin and spent 62 of its turns waiting
for room in the queue.

What the pin did is in `mine/trace.jsonl`. Save this as `edges.py` in `mine`. It prints every change of pin 0 and
reads the byte back from the lengths of the pulses:

```python
import json
import sys

US = 25                                    # ticks in a microsecond
level, since, pulses = None, 0, []
for line in open(sys.argv[1]):
    record = json.loads(line)
    if "uio_out" not in record or not record["uio_oe"] & 1:
        continue                           # nothing about pin 0, or the chip is not driving it
    now = record["uio_out"] & 1
    if now != level:
        if level is not None:
            print(f"tick {record['t']:4}: pin 0 -> {now}  (after {record['t'] - since} ticks)")
        if level == 1:
            pulses.append(record["t"] - since)
        level, since = now, record["t"]
bits = "".join("1" if p == 2 * US else "0" for p in pulses[1:])
print(f"start pulse {pulses[0]} ticks; bits {bits} = 0x{int(bits, 2):02X}")
```

```text
$ python ../mine/edges.py ../mine/trace.jsonl
tick   42: pin 0 -> 1  (after 25 ticks)
tick  142: pin 0 -> 0  (after 100 ticks)
tick  167: pin 0 -> 1  (after 25 ticks)
tick  217: pin 0 -> 0  (after 50 ticks)
...
tick  642: pin 0 -> 0  (after 50 ticks)
start pulse 100 ticks; bits 10100101 = 0xA5
```

The first change to high was queued for tick 16 + 25 = 41. A change shows on the pin one tick after its deadline,
always, so the lengths are exact. The pin went low at tick 17, which is not in the list because the chip did not drive
it before.

Every stretch is 25, 50 or 100 ticks, to the tick, although the program takes one instruction more for a 1 than for a
0 and waits for the queue in between.

## 6. Edit it

In `pulse.asm`, change `0xA500` to `0x4800`. 0x48 is the letter H. Assemble, certify, simulate and read the pin again:

```text
$ python -m escasm ../mine/pulse.asm
$ python -m escert ../mine/pulse.asm
$ python -m esciss ../mine/pulse.json --ticks 3000 --trace ../mine/trace.jsonl
$ python ../mine/edges.py ../mine/trace.jsonl
...
start pulse 100 ticks; bits 01001000 = 0x48
```

Pulse lengths, the number of bits or a second byte are changed in the same way. `edges.py` knows only this code, so a
new one needs a change there too. Change the byte back to `0xA500` before you go on, so that your numbers match the
ones below.

## 7. Load it into the chip

The chip has no program of its own when it starts. Another computer, the **host**, writes one into it over SPI, a
common four-wire link, and starts it. From then on the chip alone times the pins, and the host is free. It can stop
the program, load another, and pass data to and from a program that asks for some. Nothing in the chip's circuit
changes for a new protocol.

This step does that with the chip's own design files, the Verilog in `src/` that the silicon is made from, run in a
circuit simulator. It needs the Codespace of step 1, or [Linux or WSL2 with the tools](05-TOOLCHAIN.md#setting-up). Go
up to the main folder first:

```text
$ cd ..
$ make load PROGRAM=mine/pulse.asm
ctx 0: CHECKED, min_lead >= 9 (36 event sites, 127 states)
...
status {'running': False, 'irq': False, 'fault': False, 'host_err': False, 'version': 12, ...}
pulse.asm              halt   ok    digest 0x0fa363d1 model 0x0fa363d1; min lead 0:9 (cert 9)
ctx 0 min_lead 9 wait_full 62
...
first fault none
THE CHIP MATCHES THE MODEL
pins recorded in mine/pulse.chip.jsonl
```

It takes about a minute. `make load` certifies the program again and refuses one that is not CHECKED. The script that
runs a real board then resets the chip, writes the program over its SPI pins, reads it back and starts it. While it
runs, the chip folds every instruction it completes, every value that one writes to a general register and every change
of its pins into one 32-bit number, the [digest](13-TAPE-AND-DIGEST.md). The simulator does the same, and the two
numbers agree.

The chip's pin was recorded too. The reader from step 5 gives the same lines for it, tick for tick:

```text
$ python mine/edges.py mine/pulse.chip.jsonl
tick   42: pin 0 -> 1  (after 25 ticks)
...
start pulse 100 ticks; bits 10100101 = 0xA5
```

## 8. On a board

This is the same step on a Tiny Tapeout demo board that carries the chip. [Bring-up](16-BRING-UP.md#equipment) says
how to connect the board and what its firmware has to support. In the main folder, put the program and its prediction
into one file, copy it to the board with the three scripts it needs, and run it:

```sh
python -m pip install mpremote
python sw/rp2350/make_bundle.py mine/board mine/pulse.asm
mpremote fs cp sw/eschost/protocol.py sw/rp2350/bringup.py sw/rp2350/escapement_demo.py mine/board/pulse.json :
mpremote exec "import escapement_demo; escapement_demo.run('pulse.json')"
```

The output has the same form as in step 7 and ends with `THE CHIP MATCHES THE MODEL`. The signal is on `uio[0]`. It is
over after 26 µs, so an oscilloscope has to be set to a single capture before the last command, triggered by a falling
edge: the board holds the pin high until the chip drives it.

Without the chip, an [FPGA board and a Raspberry Pi Pico](../fpga/tangprimer25k/README.md#running-it) can take its
place. Its setup also copies `barepico.py`, which stands in for the board's firmware. The files above are copied in
the same way, and the last line is

```sh
mpremote exec "import escapement_demo, barepico; escapement_demo.run('pulse.json', barepico.open_io())"
```

This program ran on those two boards on 28 December 2026 and gave [the digest of step
7](../fpga/results/2026-12-28-bench/log-tutorial.txt).

## 9. Stop it halfway

A program can crash in the middle of a byte. Go back into `sw` and stop context 0 at tick 300, during the third bit.
The simulator also takes the source file and assembles it itself:

```text
$ python -m esciss ../mine/pulse.asm --ticks 3000 --stop 0:300 --trace ../mine/cut.jsonl
$ python ../mine/edges.py ../mine/cut.jsonl
...
tick  292: pin 0 -> 1  (after 25 ticks)
start pulse 100 ticks; bits 10 = 0x02
```

A context that stops lets go of its pin and loses the changes still in its queue. A receiver got two bits of the eight.

Now give the program an [**understudy**](32-UNDERSTUDY.md): a second copy in context 1, which follows the first one
tick behind and holds the same changes in a queue of its own. `pulse.asm` stays as it is:

```text
$ python -m esciss ../mine/pulse.asm --ticks 3000 --understudy --stop 0:300 --trace ../mine/whole.jsonl
$ python ../mine/edges.py ../mine/whole.jsonl
...
tick  293: pin 0 -> 1  (after 25 ticks)
tick  343: pin 0 -> 0  (after 50 ticks)
...
start pulse 100 ticks; bits 10100101 = 0xA5
```

Context 0 stopped at the same tick. Its understudy has driven the pin from there: the pulse that was under way is 50
ticks long, to the tick, and the byte is whole. Every change comes one tick later than in step 5, before the stop as
well as after it.

A crash hands the pin over in the same way as a stop. For the circuit this is [proved](32-UNDERSTUDY.md#proof), and
[measured](32-UNDERSTUDY.md#measurements) on the FPGA. A mistake in `pulse.asm` itself would crash both copies, so the
understudy can also be [a second program](32-UNDERSTUDY.md#two-programs), written separately for the same pin.

## 10. Ask for too much

Change the unit in `pulse.asm` from 25 ticks to 5, so that a "microsecond" lasts 200 ns:

```text
.equ US, 5
```

```text
$ python -m escert ../mine/pulse.asm
ctx 0: REFUTED at pc 7: PAST lead in [-8, -7] witness {'seed': 0, 'tick': 63, 'pc': 7, 'subcode': 3, 'strategy': 'random'}
```

A bit now lasts 10 or 15 ticks. One turn of the loop is seven or eight instructions of four ticks, 28 or 32. The
program falls behind, and the `EMIT` at address 7, the first in the loop, would ask for a tick that was 7 or 8 ticks
ago. The witness is a run in which that happens, at tick 63. Here is that run:

```text
$ python -m esciss ../mine/pulse.asm --ticks 3000
...
first fault: cause=3 subcode=3 ctx=0 pc=7 tick=63
```

The chip does not send the change late. It [refuses it](02-ISA.md#admission-and-faults), stops the program, lets go of
the pin and records the reason: cause 3, a change refused; subcode 3, its deadline had passed; at address 7, on tick
63. This is so for any program, certified or not, and it is [proved for the
circuit](00-WRITEUP.md#1-an-edge-has-a-deadline).

Other values of `US` show where the limit is:

| `US` | `escert` |
| ---: | --- |
| 10 | REFUTED at pc 7 |
| 11 | NOT_PROVEN at pc 15 |
| 12 | CHECKED, min_lead >= 9 |

A 0 takes the program 28 ticks and lasts 2 × `US`, so below 14 the program loses a little with every 0. At 12 the head
start from the start pulse and the queue is enough for eight bits. It is not for 32 zeros: with `LDLC 32` and `MOVHI
r0, 0`, 12 and 13 are REFUTED and 14 is CHECKED.

At 11 the answer depends on the byte. Only a 0 loses time. 0xA5 has four of them and is sent on time. Eight are too
many: with `MOVHI r0, 0` the program is REFUTED. `escert` does not use the value in `r0`, so it finds the path with
eight 0s, but no run of this program takes it, and there is no witness to show. NOT_PROVEN counts as a no: the tools
of steps 7 and 8 load only what is CHECKED.

## If a step fails

| Message | Reason |
| --- | --- |
| `No module named escasm`, `escert` or `esciss` | The terminal is not in `sw` |
| `No module named 'yaml'` | `python -m pip install pyyaml` has not run, or ran for another Python |
| `externally-managed-environment` | The system protects its own Python. `python3 -m venv .venv`, then `source .venv/bin/activate`, and install again. A new terminal needs the second command again |
| `No such file or directory: '../mine/pulse.asm'` | The file is somewhere else, or an editor has saved it as `pulse.asm.txt` |
| `pulse.asm:13: unknown mnemonic 'ADTT'` | A typing error, in line 13 |
| REFUTED or NOT_PROVEN in step 4 | A line differs from the program above. The `pc` in the message is the address in the listing of step 3 |
| `No rule to make target 'load'` | The terminal is in `sw`. `make load` runs in the main folder |
| `iverilog` is not found | Step 7 needs the Codespace or the [toolchain](05-TOOLCHAIN.md#setting-up) |

## A protocol of your own

The [firmware guide](14-FIRMWARE-GUIDE.md) goes on from here: how to read pins, take data from the host, and count
whether a protocol fits. [02-ISA](02-ISA.md) lists the instructions. A good program of the library to start from is
[`uart_tx`](../firmware/uart_tx.asm), 20 words long, and [the protocol list](31-PROTOCOLS.md) names the others. A
protocol that only sends pulses, like this one, can also be written as [a table](18-PROTOCOLS-AS-DATA.md), from which
the program is made. That page makes [an invented remote
control](18-PROTOCOLS-AS-DATA.md#a-protocol-of-your-own) that way, both the sender and the receiver.
