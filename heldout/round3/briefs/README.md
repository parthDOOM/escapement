# Conventions of the twelve briefs

- **Pins** are bits of bank A and can be moved with their parameter. *Open drain* means the chip only pulls low.
- **Parameters** every program takes: `CTX` (0 to 3), `CLK_KHZ`, its pins, and what its brief adds.
- **Builds** offered with the hand-in include 25 and 50 MHz, one clock that divides the bit time badly (33,333 kHz),
  and one with another context and other pins. A brief may set a lowest clock.
- **Words** are the 32-bit words of the context's host mailbox. Bits a brief does not mention are 0 from the program
  and ignored by it. The host may be late with a word or in reading one, and that never bends a bit on the wire unless
  the brief says how. A program that answers or listens does not wait for its host: if two of its words are still
  unread, later ones are lost.
- **Times we send** follow the brief's range. Where it gives one value, every edge is within one tick of where the
  value puts it, counted from the start of the frame, so errors do not add up over a frame. A time counted from an
  edge the chip receives is met within 28 ticks.
- **Times we receive** may be anywhere in the brief's range.
- Marked **(ours)**: a rule the source leaves open and the brief fixes.
- **Violations** are what the checker must be shown to reject. They are planted in a correct recording or in the pins
  of a working model, one at a time.
