# `sbw`: Spy-Bi-Wire

**Group:** turnaround. **The chip is the programmer** of an MSP430F5xx or F6xx over its two-wire form of
JTAG.

**Source.** Texas Instruments, *MSP430 Programming With the JTAG Interface*, SLAU320AJ, May 2021, sections 2.2.2, 2.2.3
and 2.3.1.

| Pin | Default | Drive |
| --- | ---: | --- |
| `PIN_TCK` | 0 | SBWTCK, output |
| `PIN_TDIO` | 1 | SBWTDIO, driven in the TMS and TDI slots, let go in the TDO slot. Pulled up on the board |

**Parameters.** `SLOT_NS` (default 1,000, from 500 to 10,000), the length of a slot.

## On the wire

- Every JTAG clock is three slots, each a low and a high half of SBWTCK: TMS, TDI, TDO. The target takes TMS and TDI on
  the falling edge that starts their slot, and they are stable for 100 ns on both sides of it (ours).
- After the rising edge of the TDI slot the master lets go of SBWTDIO. The target drives TDO while SBWTCK is low in the
  TDO slot. The master reads it at the end of that low half, and drives again only after the rising edge.
- SBWTCK is never low for more than 7 µs, whatever the host does. Between slots it rests high.
- **Entry:** SBWTDIO high, SBWTCK low for 100 µs or more, then high, then one clock with SBWTDIO high. After it come the
  slots.
- **Reset of the TAP:** six clocks with TMS 1 and one with TMS 0, which end in Run-Test/Idle.
- **Instruction shift:** TMS 1, 1, 0, 0, then eight bits, least significant first, with TMS 1 on the last, then TMS 1,
  0. The target's JTAG version comes back on TDO, most significant bit first.
- **Data shift:** TMS 1, 0, 0, then 16 bits, most significant first, with TMS 1 on the last, then TMS 1, 0.
- In Run-Test/Idle the TDI slot also sets the CPU clock TCLK, which follows SBWTDIO there. To take TCLK from 1 to 0 with
  one falling edge and no other, SBWTDIO goes high in the low half of the TMS slot. Shifts leave TCLK at 1 (ours).
- **Release:** SBWTCK low for more than 100 µs. This is the one long low.

## Host words

| Direction | Word |
| --- | --- |
| To the program | `[31:28]` = 1: enter and reset the TAP. = 2: shift instruction `[7:0]`. = 3: shift data `[15:0]`. = 4: set TCLK to `[0]`. = 5: release |
| From the program | for 2 the JTAG version in `[7:0]`, for 3 the data in `[15:0]`, for the others 0, each with `[31:28]` as asked |

## Worked example

- After entry, instruction `83` returns `91` from a target with that version. Data `158B` then goes out as the bits
  0001 0101 1000 1011.

## Bad peer

No target (TDIO stays high), a target that stays silent in the middle of a shift, a host 100 µs late with a word, a
second entry without a release. After each, entry and an instruction shift work.

## Violations the checker must reject

SBWTCK low for 8 µs; SBWTDIO driven in the low half of the TDO slot; TMS changed near its falling edge; TMS 0 on the
last bit; a data shift least significant bit first.

**Left out:** programming flash, the boot loader's entry, and the fuse check, which older families need.
