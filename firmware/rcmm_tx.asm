; RC-MM infrared transmitter: the chip sends the host's 12- and 24-bit RC-MM messages on an IR
; LED, with the 36 kHz carrier made here. Reference: SB-Projects knowledge base, "Philips RC-MM
; Protocol" (sbprojects.net, last updated 17 July 2025; Philips' own text is not public): a
; 36 kHz carrier, its duty cycle 1:3 or 1:4; a header mark of 416.7 us (15 carrier periods)
; and a space of 277.8 us (10); then 2 bits a symbol, most significant first: a mark of
; 166.7 us (6 periods) and a space of 277.8, 444.4, 611.1 or 777.8 us (10, 16, 22, 28
; periods) for 00, 01, 10, 11; 12 or 24 bits a message; a repetition time of 27.778 ms
; (36 messages a second: 1000 carrier periods) and a signal-free time of 3.36 ms after each
; message. A pulse-position code needs a mark to end its last symbol's space: the program
; closes each message with a symbol mark (6 periods).
;
; Host (mailbox, context CTX), one word a message: [23:0] the bits, [24] 1 for 24 bits (else
; the 12 in [11:0]). Messages start 1000 carrier periods apart at least (27.778 ms), which
; leaves the signal-free time and more after the longest (24 bits of 11s: 439 periods,
; 12.2 ms). No reply.
;
; Everything is counted in carrier periods of P ticks (1/36 kHz, rounded): a period of a mark
; is the LED on for P/4 (a 1:3 duty cycle) and off for the rest; a space is the LED off. The
; data is held left-aligned with a 1 after it, so the symbol loop ends when only that 1 is
; left, for either length.
;
; Registers: r0 the bits; r1 scratch; r2 a time; r3 the earliest next start.

.default CTX, 0
.default CLK_KHZ, 25000
.default PIN_IR, 0
.equ P, (CLK_KHZ * 1000 + 18000) // 36000      ; a carrier period, 27.78 us
.equ ON, (P + 2) // 4                           ; on a quarter of it
.equ SLOT, (CLK_KHZ * 27778 + 999) // 1000       ; 27.778 ms (1000 periods of 36 kHz), rounded up
.equ IR, 1 << PIN_IR
.equ LEAD, 40

.entry CTX, main
.own   PIN_IR, CTX

main:
    ADDT  40
    EMIT  IR, 0, IR                      ; the LED off
    WAITT
word:                                    ; (the next message may start from now on)
    POP   r0
    MOV   r1, r0
    SHR   r1, 24
    TSTI  r1, 1
    JZ    twelve
    SHL   r0, 8                          ; 24 bits, left-aligned, and the closing 1
    ADDI  r0, 0x80
    JMP   aligned
twelve:
    SHL   r0, 20                         ; 12 bits
    MOVI  r1, 0x8
    SHL   r1, 16
    OR    r0, r1                         ; the closing 1 at bit 19
aligned:
    RDTIME r2                            ; take the timeline up from now
    ADDI  r2, LEAD
    SETT  r2
    LDLC  15                             ; the header mark: 15 periods
hmark:
    EMIT  IR, IR, IR
    ADDT  ON
    EMIT  IR, 0, IR
    ADDT  P - ON
    DJNZ  hmark
    ADDT  10 * P                         ; the header space
    MOV   r3, r2
    MOVI  r1, SLOT & 0xFFFF
    MOVHI r1, SLOT >> 16
    ADD   r3, r1                         ; the next message 1000 periods on at the earliest
symbol:
    LDLC  6                              ; a symbol's mark: 6 periods
smark:
    EMIT  IR, IR, IR
    ADDT  ON
    EMIT  IR, 0, IR
    ADDT  P - ON
    DJNZ  smark
    MOV   r1, r0
    SHL   r1, 1
    JZ    done                           ; only the closing 1 left: that mark ended the message
    MOV   r1, r0
    SHR   r1, 30                         ; the next 2 bits: their space
    SHL   r0, 2
    CMPI  r1, 2
    JC    low
    JZ    s10
    ADDT  28 * P                         ; 11
    JMP   symbol
s10:
    ADDT  22 * P                         ; 10
    JMP   symbol
low:
    CMPI  r1, 0
    JZ    s00
    ADDT  16 * P                         ; 01
    JMP   symbol
s00:
    ADDT  10 * P                         ; 00
    JMP   symbol
done:
    WAITT                                ; the closing mark out
    SETT  r3                             ; the next message's earliest start: waited for here,
    WAITT                                ; not after the POP (a host that is silent for 2^31
    JMP   word                           ; ticks would make r3 look like a tick to come)
