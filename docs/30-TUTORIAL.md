# Tutorial: a protocol of your own, from source to certificate

This tutorial takes about twenty minutes. You will write a program for a protocol that no one
designed this chip for, prove its timing, run it on the simulator, read its edges back, and
then ask the chip for more than it can do and watch the request refused. You need Python 3.10
or later, this repository and one package, `python -m pip install pyyaml`. Every output below
was produced by the commands
shown, and `sw/tests/test_tutorial.py` runs them again on every change.

The protocol is invented for the tutorial, so nothing in the library already speaks it: one
byte, most significant bit first, sent as pulse widths on pin 0. A 4 µs start pulse comes
first; then each bit is 1 µs low followed by 1 µs high for a 0 or 2 µs high for a 1.

## 1. Write it

Make a folder `mine/` at the top of the repository and save this as `mine/pulse.asm`:

```asm
; A pulse-width code on pin 0: a 4 us start pulse, then the byte 0xA5, most significant
; bit first. Each bit is 1 us low, then 1 us high for a 0 or 2 us high for a 1.

.default CLK_KHZ, 25000
.equ US, CLK_KHZ // 1000          ; ticks per microsecond: 25 at 25 MHz
.equ OUT, 1                       ; pin 0

.entry 0, start
.own   0, 0

start:
    ADDT  16                      ; the first deadline, 16 ticks from now
    EMIT  OUT, 0, OUT             ; drive the pin low
    ADDT  US
    EMIT  OUT, OUT, OUT           ; start pulse
    ADDT  4 * US
    MOVHI r0, 0xA500              ; the byte, in the top bits of r0
    LDLC  8
bit:
    EMIT  OUT, 0, OUT             ; 1 us low
    ADDT  US
    EMIT  OUT, OUT, OUT           ; then high
    ADDT  US
    SHL   r0, 1                   ; C = the next bit
    JNC   zero
    ADDT  US                      ; a 1 stays high 1 us longer
zero:
    DJNZ  bit
    EMIT  OUT, 0, OUT             ; end low
    HALT
```

Two registers do the timing. `tmr` holds a deadline, an absolute tick of the chip's clock
(one tick is 40 ns at 25 MHz), and `ADDT` moves it forward. `EMIT mask, value, oe` does not
change the pin: it queues the change, to happen exactly on the tick in `tmr`. The queue holds
four events, and `EMIT` waits while it is full, so the program runs up to four edges ahead of
the pin and the pin keeps the time. `.entry` starts context 0 at `start`, and `.own` gives it
pin 0; a context may drive only the pins it owns.

## 2. Assemble it

From `sw/`:

```text
$ python -m escasm ../mine/pulse.asm -l
../mine/pulse.asm: 17 words -> ../mine/pulse.json
  0  22000010  ADDT  16                      ; the first deadline, 16 ticks from now
  1  28010001  EMIT  OUT, 0, OUT             ; drive the pin low
  2  22000019  ADDT  US
  ...
 16  02000000  HALT
```

Seventeen 32-bit words, written to `mine/pulse.json`. The [instruction set](02-ISA.md) gives
each encoding.

## 3. Certify it

```text
$ python -m escert ../mine/pulse.asm
ctx 0: CHECKED, min_lead >= 9 (36 event sites, 127 states)
```

`escert` follows every path through the program, both ways of every branch, and works out
how early each event is queued before its deadline. CHECKED means that on every path every
event is queued at least 9 ticks before it is due, so the chip will never have to refuse one.
The lead is the program's margin: a slower clock or a longer loop would use it up.

## 4. Run it on the simulator

```text
$ python -m esciss ../mine/pulse.json --ticks 3000 --trace ../mine/trace.jsonl
run cycles: 645 (last t = 644), 0.02 s
commits: 161 (C 69, W 92, F 0)
ctx0: HALTED   pc= 16 r0=0x00000000 r1=0x00000000 r2=0x00000000 r3=0x00000000 tmr=641 min_lead=9 max_occ=4 wait_full=62 pass=0 fail=0 irq=0:0
...
first fault: none
```

The simulator, `esciss`, is the reference model the RTL is checked against in lockstep. Its
measured `min_lead=9` is the certificate's bound, met exactly, and `wait_full=62` counts the
commit slots in which an `EMIT` waited for room in the full queue: the program spent much
of its time ahead of the pin, as intended.

The trace has one record per tick with the pin levels. Save this as `mine/edges.py`; it
prints each edge of pin 0 and decodes the byte from the high times:

```python
import json
import sys

US = 25                                    # ticks per microsecond at 25 MHz
level, since, highs = None, 0, []
for line in open(sys.argv[1]):
    rec = json.loads(line)
    if "uio_out" not in rec or not rec["uio_oe"] & 1:
        continue
    now = rec["uio_out"] & 1
    if now != level:
        if level is not None:
            print(f"tick {rec['t']:4}: pin 0 -> {now}  (after {rec['t'] - since} ticks)")
        if level == 1:
            highs.append(rec["t"] - since)
        level, since = now, rec["t"]
bits = "".join("1" if h == 2 * US else "0" for h in highs[1:])   # highs[0] is the start pulse
print(f"start pulse {highs[0]} ticks; bits {bits} = 0x{int(bits, 2):02X}")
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

Every interval is exactly 25, 50 or 100 ticks: the loop's branches and its waits on the full
queue move none of them.

## 5. Ask for too much

Change the unit from a microsecond to five ticks, 200 ns:

```asm
.equ US, 5
```

```text
$ python -m escert ../mine/pulse.asm
ctx 0: REFUTED at pc 7: PAST lead in [-8, -7] witness {'seed': 0, 'tick': 63, 'pc': 7, 'subcode': 3, 'strategy': 'random'}
```

A bit now lasts 10 to 15 ticks, but one turn of the loop is seven or eight instructions, and a
context commits one instruction every 4 ticks: 28 to 32 ticks. The loop falls behind, and the
`EMIT` at pc 7 would be queued 7 or 8 ticks after its deadline. `escert` says so, and gives a
witness: the tick at which the simulator, run on this program, meets the fault. Run it there:

```text
$ python -m esciss ../mine/pulse.asm --ticks 3000
...
first fault: cause=3 subcode=3 ctx=0 pc=7 tick=63
```

Cause 3 is ADMIT and subcode 3 is PAST ([admission and faults](02-ISA.md#admission-and-faults)):
the chip refused the late event. It does not send the edge late; it stops the context,
releases its pins and records why, at the instruction and tick `escert` named. A late edge
cannot reach a pin, whatever the program does; the
[write-up](00-WRITEUP.md#2-deciding-an-edge-and-making-it) explains how the hardware makes
sure of that and how it is proved.

## 6. Find the limit

Try a few units between five ticks and a microsecond:

| `US` | `escert` |
| ---: | --- |
| 10 | REFUTED at pc 7 |
| 11 | NOT_PROVEN at pc 15 |
| 12 | CHECKED, min_lead >= 9 |

NOT_PROVEN means that `escert` could neither prove the program on time nor find inputs that
make it late. It is never counted as safe: ordinary [board bundles](16-BRING-UP.md) require
CHECKED for every context.

The limit follows from the loop. A 0 bit costs seven instructions, 28 ticks, and lasts
2 × `US`; below 14 ticks the loop loses time on each 0 bit, and only the head start that the
queue and the start pulse give it carries eight bits through. With 32 zero bits (`LDLC 32`
and `MOVHI r0, 0`), 12 ticks is REFUTED and 14 is CHECKED.

## Where next

- [Firmware guide](14-FIRMWARE-GUIDE.md): the idioms the library uses to keep edges on time,
  and how to budget a protocol's instructions.
- [Protocols as data](18-PROTOCOLS-AS-DATA.md): for a timing-only transmitter like this one,
  `escgen` writes and certifies the program from a table.
- `make quickstart` runs the library's UART transmitter the same way and then on the chip's
  RTL, loaded over the SPI host port, with the chip's execution digest compared with the
  simulator's.
- [Bring-up](16-BRING-UP.md) takes a program to the Tiny Tapeout demo board as a bundle.
- [Instruction set](02-ISA.md) and [semantics](11-SEMANTICS.md) define the machine exactly.
