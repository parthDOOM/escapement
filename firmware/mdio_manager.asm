; MDIO manager (IEEE 802.3 clause 22 station management): the chip sources MDC and reads and
; writes a PHY's registers over MDIO. Reference: IEEE Std 802.3, clause 22: the management
; frame (PRE 32 ones, ST 01, OP 10 read or 01 write, PHYAD, REGAD, TA, 16 data bits, IDLE),
; MDC at 400 ns a period at least, high and low 160 ns at least, aperiodic (no maximum: it
; stops between frames); MDIO from the STA stable 10 ns before and after each rising edge of
; MDC, and from the PHY valid 0 to 300 ns after a rising edge.
;
; Host (mailbox, context CTX): each word is one frame from ST to the last data bit, as it goes
; on the line: [31:30] ST, [29:28] OP, [27:23] PHYAD, [22:18] REGAD, [17:16] TA, [15:0]
; DATA. The program sends the 32-bit preamble, then the word MSB first. If OP's high bit is
; set (a read), it drives the first 14 bits, lets go of MDIO for the rest, and pushes back
; what the line carried in the last 18: [17] the first TA bit (1, nobody drives it), [16] the
; second (0 when a PHY answers, 1 when none does), [15:0] the register. Otherwise (a write) it
; drives all 32 bits, TA included, and pushes nothing.
;
; Each bit is a period of 2H ticks that starts with MDC falling at T: the STA's bit goes out at
; T + 1, MDC rises at T + H (where the PHY samples it: setup H - 1 ticks, hold H + 1 ticks),
; and the next period starts at T + 2H. A bit the PHY drives is sampled at T + 2H - 1, the
; tick before the rising edge, which is 2H - 1 ticks after the last rising edge, beyond the
; PHY's 300 ns. MDC idles low and MDIO is released (IDLE) between frames.
;
; Registers: r0 the frame; r1 scratch (the read flag); r2 the deadline, then the reply.

.default CTX, 0
.default CLK_KHZ, 25000
.default MDC_KHZ, 800                    ; MDC at most this fast
.default PIN_MDC, 0
.default PIN_MDIO, 1
.equ H, (CLK_KHZ + 2 * MDC_KHZ - 1) // (2 * MDC_KHZ)   ; half an MDC period, ticks (rounded up)
.equ MDC, 1 << PIN_MDC
.equ MDIO, 1 << PIN_MDIO
.equ LEAD, 24
.assert H * 5000 >= CLK_KHZ, MDC's period must be 400 ns at least (2.5 MHz)
.assert H >= 14, a half period of 14 ticks or more: below it the bit loops fall behind their edges

.entry CTX, main
.own   PIN_MDC, CTX
.own   PIN_MDIO, CTX

main:
    ADDT  40
    EMIT  MDC | MDIO, 0, MDC             ; MDC low, MDIO released (IDLE)
frame:
    POP   r0
    LDSH  r0
    MOV   r1, r0
    SHR   r1, 29                         ; r1 = 1: a read
    RDTIME r2
    ADDI  r2, LEAD
    SETT  r2
    EMIT  MDIO, MDIO, MDIO               ; drive MDIO high: the preamble
    ADDT  1
    LDLC  32
pre:
    EMIT  MDC, 0, MDC
    ADDT  H
    EMIT  MDC, MDC, MDC                  ; the PHY counts a one
    ADDT  H
    DJNZ  pre
    TSTI  r1, 1
    JZ    write
    LDLC  14                             ; ST, OP, PHYAD, REGAD
rd_out:
    EMIT  MDC, 0, MDC
    ADDT  1
    EMITX MDIO, MSB, MDIO
    ADDT  H - 1
    EMIT  MDC, MDC, MDC
    ADDT  H
    DJNZ  rd_out
    EMIT  MDC, 0, MDC                    ; TA's first bit: let go of MDIO
    ADDT  1
    EMIT  MDIO, 0, 0
    ADDT  H - 2
    SAMPLE PIN_MDIO, MSB
    ADDT  1
    EMIT  MDC, MDC, MDC
    ADDT  H
    LDLC  17                             ; TA's second bit and the 16 data bits, the PHY's
rd_in:
    EMIT  MDC, 0, MDC
    ADDT  H - 1
    SAMPLE PIN_MDIO, MSB
    ADDT  1
    EMIT  MDC, MDC, MDC
    ADDT  H
    DJNZ  rd_in
    EMIT  MDC, 0, MDC                    ; MDC low after the last edge
    WAITT
    GETI  r2                             ; the 18 samples, the first in bit 17
    PUSH  r2
    JMP   frame
write:
    LDLC  32                             ; ST to the last data bit, TA 10 among them
wr:
    EMIT  MDC, 0, MDC
    ADDT  1
    EMITX MDIO, MSB, MDIO
    ADDT  H - 1
    EMIT  MDC, MDC, MDC
    ADDT  H
    DJNZ  wr
    EMIT  MDC, 0, MDC                    ; MDC low, the last bit held through its edge,
    ADDT  1
    EMIT  MDIO, 0, 0                     ; then IDLE
    WAITT
    JMP   frame
