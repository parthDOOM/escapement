; Master of Silicon Labs' C2 interface: the programmer's end of the two wires of an EFM8 or C8051 microcontroller.
; Held-out round 3, written 2027-01-01 from the brief heldout/round3/briefs/c2.md (AN127 revision 1.4, sections 1.1-1.5).
;
;   pin PIN_CK (0)    out, push-pull: C2CK, high at rest
;   pin PIN_D (1)     in and out: C2D, driven only in the master's fields, pulled up on the board
; Context CTX (0), paired: context CTX ^ 2 stays off. Clock CLK_KHZ (25 MHz). CK_NS (1,000; 400 to 8,000): the period of
; a strobe. WAIT_MAX (200): the zeros accepted in a WAIT field. A period has to be 18 ticks or more, or it is refused.
;
; What it does:
; - A frame begins when every word it needs is there, so a late host never stretches C2CK.
; - The falling edges of a frame are CK_NS apart, rounded to the tick below, and the fractions are carried on. C2CK is low
;   for a fifth of the period.
; - C2D changes one tick after C2CK fell, and is let go on the falling edge of the first strobe that is the target's.
; - In WAIT each bit is read 120 ns and a tick after the rise, and the next strobe waits for the decision. Where CK_NS is too
;   short for that (under 27 ticks at 50 MHz), C2CK stays high longer there. Other bits are read just before the next fall.
; - After WAIT_MAX + 1 zeros it sends a STOP and tells the host F.
; - A reset is 25 us low and 3 us high.
;
; Host (mailbox, context CTX): requests in, [31:28] = 1 reset, 2 write address [7:0], 3 read address, 4 write [25:24] + 1
; bytes, which are the next word, lowest first, 5 read [25:24] + 1 bytes. Out: the same [31:28] when it is done, for 3 with
; the address in [7:0], for 5 and then the data in a second word. F in [31:28]: WAIT did not end.
.default CTX, 0
.default CLK_KHZ, 25000
.default PIN_CK, 0
.default PIN_D, 1
.default CK_NS, 1000
.default WAIT_MAX, 200
.equ CK, 1 << PIN_CK
.equ D, 1 << PIN_D
.equ P, CK_NS * CLK_KHZ // 1000000
.equ FRAC, ((CK_NS * CLK_KHZ % 1000000) << 32) // 1000000
.equ L80, (80 * CLK_KHZ + 999999) // 1000000
.equ L, P // 5 + (L80 - P // 5) * (P // 5 < L80)
.equ V, (120 * CLK_KHZ + 999999) // 1000000
.equ SW, L + V + 3                ; in WAIT: the sample sees the pin two ticks earlier
.equ PW, P + (SW + 14 - P) * (P < SW + 14)
.equ T_RESET, 25 * CLK_KHZ // 1000
.equ T_AFTER, 3 * CLK_KHZ // 1000
.equ LAT, 24
.equ ZEROS, 0x100000000 - WAIT_MAX - 1
.assert 400 <= CK_NS <= 8000, a strobe period of 400 to 8000 ns
.assert P >= 18, the strobe period is too short at this clock
.assert P - 3 >= L + V, no time to read the target
.assert 0 <= WAIT_MAX < 65536, WAIT_MAX
.entry CTX, main
.pair CTX
.own PIN_CK, CTX
.own PIN_D, CTX

; r0: data, or the length less one of a read, or what the host is told. r1: at hand. r2, r3: the fraction of a tick so far, and of a period.
; r4: the request, then minus the bytes to come. r5: the zeros of WAIT, counted up to 2^32.
main:
    ADDT  40
    EMIT  CK, CK, CK
    MOVI  r3, FRAC & 0xFFFF
    MOVHI r3, FRAC >> 16
    WAITT
next:
    POP   r4
    MOV   r1, r4
    SHR   r1, 28
    CMPI  r1, 2
    JZ    awrite
    CMPI  r1, 3
    JZ    aread
    CMPI  r1, 4
    JZ    dwrite
    CMPI  r1, 5
    JZ    dread
    CMPI  r1, 1
    JNZ   next

    RDTIME r1
    ADDI  r1, LAT
    SETT  r1
    EMIT  CK, 0, CK
    ADDT  T_RESET
    EMIT  CK, CK, CK
    ADDT  T_AFTER
    WAITT
    MOVI  r0, 0
    MOVHI r0, 0x1000
tell:                           ; nothing is due here
    PUSH  r0
    JMP   next

awrite:
    MOV   r1, r4
    SHL   r1, 24
    SHR   r1, 22
    ADDI  r1, 3                 ; 1 1 and the address
    LDSH  r1
    CALL  start
    LDLC  10
    CALL  out
    CALL  strobe
    WAITT
    MOVI  r0, 0
    MOVHI r0, 0x2000
    JMP   tell

aread:
    MOVI  r1, 2                 ; 0 1
    LDSH  r1
    CALL  start
    LDLC  2
    CALL  out
    LDLC  8
    MOVI  r4, 0xFFFF
    MOVHI r4, 0xFFFF            ; one byte
    MOVI  r0, 4                 ; no length: an address read
    JMP   take
aread2:                         ; r1: the byte on top
    SHR   r1, 24
    MOV   r0, r1
    MOVHI r0, 0x3000
    JMP   tell

dwrite:
    POP   r0                    ; C2CK is high for as long as that takes
    CALL  setup
    SHL   r1, 2
    ADDI  r1, 1                 ; 1 0 and the length
    LDSH  r1
    CALL  start
    LDLC  4
    CALL  out
    LDSH  r0
byte:
    LDLC  8
    CALL  out
    ADDI  r4, 1
    JNC   byte
    JMP   wait                  ; r4 = 0
dread:
    CALL  setup
    MOV   r0, r1
    SHL   r1, 2                 ; 0 0 and the length
    LDSH  r1
    CALL  start
    LDLC  4
    CALL  out
    LDLC  8

; ---- WAIT. What comes after the 1 begins with the same edge for a read and for a write
wait:
    EMIT  CK | D, 0, CK
    ADDT  L
    EMIT  CK, CK, CK
    ADDT  SW - L
.if (FRAC > 0) & (PW == P)        ; before the sample: from it to the next strobe is always the same
    ADD   r2, r3
    JNC   wait1
    ADDT  1
wait1:
.endif
    SAMPLE PIN_D, LSB
    ADDI  r5, 1                 ; C: the last zero that is accepted was the one before
    WAITT                       ; GETI would wait as well, but escert can bound this
    ADDT  PW - SW
    GETI  r1
    JNZ   got
    JNC   wait
    ADDT  8                     ; given up: a STOP, a period and a little after the last strobe
    CALL  strobe
    WAITT
    MOVI  r0, 0
    MOVHI r0, 0xF000
    JMP   tell
got:
    EMIT  CK | D, 0, CK
    ADDT  L
    EMIT  CK, CK, CK
    CMPI  r4, 0
    JNZ   take1
    ADDT  P - L                 ; that was the STOP of a write
    WAITT
    MOVI  r0, 0
    MOVHI r0, 0x4000
    JMP   tell

; ---- minus r4 bytes from the target, the first of them with lc = 8 set
take:
    EMIT  CK | D, 0, CK
    ADDT  L
    EMIT  CK, CK, CK
take1:
    ADDT  P - 1 - L
    SAMPLE PIN_D, LSB
    ADDT  1
.if FRAC > 0
    ADD   r2, r3
    JNC   take2
    ADDT  1
take2:
.endif
    DJNZ  take
    LDLC  8
    ADDI  r4, 1
    JNC   take
    CALL  strobe
    GETI  r1                    ; the last byte is on top
    WAITT
    CMPI  r0, 4
    JNC   aread2
dread2:
    CMPI  r0, 3
    JZ    dread3
    SHR   r1, 8
    ADDI  r0, 1
    JMP   dread2
dread3:
    MOVI  r0, 0
    MOVHI r0, 0x5000
    PUSH  r0
    MOV   r0, r1
    JMP   tell

; ---- r1: length - 1. r4: minus the length. r5: as many zeros below 2^32 as make WAIT too long
setup:
    MOV   r1, r4
    SHL   r1, 6
    SHR   r1, 30
    MOVI  r4, 0xFFFF
    MOVHI r4, 0xFFFF
    XOR   r4, r1
    MOVI  r5, ZEROS & 0xFFFF
    MOVHI r5, ZEROS >> 16
    RET

; ---- START: a new time base
start:
    RDTIME r1
    ADDI  r1, LAT
    SETT  r1
    MOVI  r2, 0
strobe:                         ; C2D let go
    EMIT  CK | D, 0, CK
    ADDT  L
    EMIT  CK, CK, CK
    ADDT  P - L
.if FRAC > 0
    ADD   r2, r3
    JNC   strobe1
    ADDT  1
strobe1:
.endif
    RET

; ---- lc bits from sh, the lowest first
out:
    EMIT  CK, 0, CK
    ADDT  1
    EMITX D, LSB, D
    ADDT  L - 1
    EMIT  CK, CK, CK
    ADDT  P - L
.if FRAC > 0
    ADD   r2, r3
    JNC   out1
    ADDT  1
out1:
.endif
    DJNZ  out
    RET
