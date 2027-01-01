; Tape recorder for a ZX Spectrum: plays blocks of bytes into its EAR socket, as the SAVE command writes them. Held-out
; round 3, written 2027-01-01 from the brief heldout/round3/briefs/zxtape.md (16K / 48K ZX Spectrum Reference, "Tape Data
; Structure").
;
;   pin PIN_EAR (0)   out, push-pull
; Context CTX (0). Clock CLK_KHZ (25 MHz). SPEED (1): every time is divided by it. PILOT (0): the pilot pulses of every
; block, or 0 for 8,063 before a first byte under 128 and 3,223 before any other. A 0's pulse of 855 T has to be 96 ticks or
; more, which 25 MHz keeps up to SPEED = 63.
;
; What it does:
; - A T state is 1/3.5 us. The fractions of a tick are carried on over the block and every edge is rounded to the
;   nearest tick. The level is never set but turned: a block begins at the level the last left.
; - In each bit it waits for the edge in the middle, and after the last of a byte it looks for the next word. So a word that
;   is there when the last bit begins is in time. If there is none the edge that ends the bit is the last of the block.
; - Each block is followed by a rest of 1 ms / SPEED. Then the host is told, and the next word is taken.
; - A word without the mark of a first byte between blocks is dropped.
;
; Host (mailbox, context CTX):
;   host -> chip: [7:0] a byte, [8] first of a block, [9] last; the parity byte is added
;   chip -> host: one word for each block: [7:0] the parity of what was played, [8] = 1: a byte was late and the block cut off
.default CTX, 0
.default CLK_KHZ, 25000
.default PIN_EAR, 0
.default SPEED, 1
.default PILOT, 0
.equ EAR, 1 << PIN_EAR
.equ DIV, 3500 * SPEED           ; T states in a ms
.equ I_PILOT, 2168 * CLK_KHZ // DIV
.equ F_PILOT, ((2168 * CLK_KHZ % DIV) << 32) // DIV
.equ I_SYNC1, 667 * CLK_KHZ // DIV
.equ F_SYNC1, ((667 * CLK_KHZ % DIV) << 32) // DIV
.equ I_SYNC2, 735 * CLK_KHZ // DIV
.equ F_SYNC2, ((735 * CLK_KHZ % DIV) << 32) // DIV
.equ I_ZERO, 855 * CLK_KHZ // DIV
.equ F_ZERO, ((855 * CLK_KHZ % DIV) << 32) // DIV
.equ REST, CLK_KHZ // SPEED + 2
.equ LAT, 44
.equ FIRST, 0x100
.equ LAST, 0x200
.equ PARITY, 0x400                ; ours: this is the parity byte
.assert SPEED >= 1, SPEED divides
.assert 0 <= PILOT < 65536, PILOT
.assert I_ZERO >= 96, SPEED is too much for this clock
.entry CTX, main
.own PIN_EAR, CTX

; r0: bit PIN_EAR is the level. r1: the fraction of a tick in a pulse. r2: the fraction so far. r3: the parity so far.
; r4: the word that is played. r5: its bits, the next on top.
main:
    ADDT  40
    EMIT  EAR, 0, EAR
    MOVI  r0, 0
idle:
    POP   r4
    TSTI  r4, FIRST
    JZ    idle
    RDTIME r1
    ADDI  r1, LAT
    SETT  r1
    MOVI  r2, 0
    MOVHI r2, 0x8000             ; half a tick: to the nearest
    MOVI  r3, 0
    ADDI  r0, EAR                ; the other level
    EMITR EAR, r0, EAR
    MOVI  r1, F_PILOT & 0xFFFF
    MOVHI r1, F_PILOT >> 16
.if PILOT > 0
    LDLC  PILOT
.else
    TSTI  r4, 0x80
    LDLC  8063
    JZ    pilot
    LDLC  3223
.endif
pilot:
    ADDT  I_PILOT
.if F_PILOT > 0
    ADD   r2, r1
    JNC   f1
    ADDT  1
f1:
.endif
    ADDI  r0, EAR                ; the other level
    EMITR EAR, r0, EAR
    DJNZ  pilot
    MOVI  r1, F_SYNC1 & 0xFFFF
    MOVHI r1, F_SYNC1 >> 16
    ADDT  I_SYNC1
.if F_SYNC1 > 0
    ADD   r2, r1
    JNC   f2
    ADDT  1
f2:
.endif
    ADDI  r0, EAR                ; the other level
    EMITR EAR, r0, EAR
    MOVI  r1, F_SYNC2 & 0xFFFF
    MOVHI r1, F_SYNC2 >> 16
    ADDT  I_SYNC2
.if F_SYNC2 > 0
    ADD   r2, r1
    JNC   f3
    ADDT  1
f3:
.endif
    ADDI  r0, EAR                ; the other level
    EMITR EAR, r0, EAR
    MOVI  r1, F_ZERO & 0xFFFF
    MOVHI r1, F_ZERO >> 16

byte:
    XOR   r3, r4
    MOV   r5, r4
    SHL   r5, 24
    LDLC  8
bit:
    SHL   r5, 1
    JC    one
    ADDT  I_ZERO
.if F_ZERO > 0
    ADD   r2, r1
    JNC   f4
    ADDT  1
f4:
.endif
    ADDI  r0, EAR                ; the other level
    EMITR EAR, r0, EAR
    WAITT
    ADDT  I_ZERO
.if F_ZERO > 0
    ADD   r2, r1
    JNC   f5
    ADDT  1
f5:
.endif
    ADDI  r0, EAR                ; the other level
    EMITR EAR, r0, EAR
    DJNZ  bit
    JMP   next
one:                              ; twice the time
    ADDT  I_ZERO
.if F_ZERO > 0
    ADD   r2, r1
    JNC   f6
    ADDT  1
f6:
.endif
    ADDT  I_ZERO
.if F_ZERO > 0
    ADD   r2, r1
    JNC   f7
    ADDT  1
f7:
.endif
    ADDI  r0, EAR                ; the other level
    EMITR EAR, r0, EAR
    WAITT
    ADDT  I_ZERO
.if F_ZERO > 0
    ADD   r2, r1
    JNC   f8
    ADDT  1
f8:
.endif
    ADDT  I_ZERO
.if F_ZERO > 0
    ADD   r2, r1
    JNC   f9
    ADDT  1
f9:
.endif
    ADDI  r0, EAR                ; the other level
    EMITR EAR, r0, EAR
    DJNZ  bit

next:                             ; the edge that ends the byte is queued, tmr is its tick
    TSTI  r4, PARITY
    JNZ   whole
    TSTI  r4, LAST
    JNZ   parity
    RXREADY
    JZ    late
    POP   r4
    JMP   byte
parity:
    MOV   r4, r3
    SHL   r4, 24
    SHR   r4, 24
    ADDI  r4, PARITY
    JMP   byte
late:
    SHL   r3, 24
    SHR   r3, 24
    ADDI  r3, 0x100
    JMP   rest
whole:
    MOV   r3, r4
    SHL   r3, 24
    SHR   r3, 24
rest:
    ADDT  REST
    WAITT
    PUSH  r3
    JMP   idle
