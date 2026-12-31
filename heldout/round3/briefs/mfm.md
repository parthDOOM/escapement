# `mfm`: floppy disk reader

**Group:** stream. **The chip is the data separator and formatter** that finds a sector on a 1.44 MB disk.

**Source.** ECMA-125, *Data Interchange on 90 mm Flexible Disk Cartridges using MFM Recording at 15 916 ftprad on 80
Tracks on Each Side*, December 1987, sections 9 and 10 and appendix F.

| Pin | Default | Drive |
| --- | ---: | --- |
| `PIN_RD` | 0 | input from the drive, a low pulse of 0.15 to 0.8 µs (ours) for each flux transition |

**Parameters.** None.

## On the wire

- A bit cell is 2 µs. A 1 has a transition in the middle of its cell, and there is one on the boundary between two 0s.
  Transitions are therefore 2, 3 or 4 µs apart. Bytes go most significant bit first.
- The average cell of a sector is within 2.5% of 2 µs and that of any eight cells within 8% of the sector's. Measured
  in that short average, the three spacings are 80 to 120%, 130 to 165% and 185 to 225% of a cell.
- **`A1`\*** is the byte `A1` without the transition between its third and fourth bit from the right. It occurs only at
  the start of a field.
- **Sector:** 12 bytes `00`, 3 `A1`\*, `FE`, cylinder, side, sector, `02`, CRC. Then 22 bytes `4E`, 12 `00`, 3 `A1`\*,
  `FB`, 512 bytes of data, CRC. Then 101 bytes `4E`. A track has 18 sectors, in any order.
- **CRC:** x¹⁶ + x¹² + x⁵ + 1, starting from ones, over the field from its first `A1`\*.

## Host words

| Direction | Word |
| --- | --- |
| To the program | `[23:16]` cylinder, `[8]` side, `[7:0]` sector: read it |
| From the program | the data in tape words 0 to 127, lowest byte first, then one word: `[3:0]` = 0 good, 1 wrong data CRC, 2 not among the next 40 sector headers with a right CRC, 3 its data field did not come |

A header with a wrong CRC is passed over. The program looks for 40 headers or 0.5 s, whichever is first.

## Worked examples

- The header of cylinder 0, side 0, sector 1: `A1 A1 A1 FE 00 00 01 02`, CRC `CA 6F`.
- `A1`\* gives transitions 4, 3, 4 and 3 µs apart, where `A1` would give 4, 3, 2, 2 and 3.

## Bad peer

No transitions at all, a sector that is not there, a header with a wrong CRC before the right one, a data field with
one wrong bit, noise in the gap after a header. After each, a good sector is read whole.

## Violations the checker must reject

One wrong data bit reported as good; the data of the next sector; bytes shifted by one bit; a wrong CRC not reported;
data reported before it is in the tape.

**Left out:** writing, the motor and the head, disks of 720 KB, deleted-data marks.
