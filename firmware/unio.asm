; Master of Microchip's UNI/O bus, the one wire of the 11AA and 11LC serial EEPROMs. Held-out round 3, written 2027-01-01
; from the brief heldout/round3/briefs/unio.md (UNI/O Bus Specification DS22076D; 11XX datasheet DS22067J).
;
;   pin PIN_SCIO (0)   in and out, push-pull: driven both ways while the master talks, let go in the slave's bits and at
;                      rest. Pulled up on the board
; Context CTX (0). Clock CLK_KHZ (25 MHz), BIT_KHZ (50; 10 to 100). A half bit has to be 120 ticks or more.
;
; What it does:
; - Half bits are rounded to the tick below, and the fractions are carried on, from the rise that ends the header's low.
; - Header: 6 us low, 55, MAK, and a bit in which the slave never answers. 11 us or more after the command before, 601 us
;   or more after an error, and after 601 us more where the host asks for a standby pulse.
; - A SAK is low at a quarter of its bit and high at three quarters. A bit that is read is what the line has at three quarters.
; - At the start of the MAK bit it looks for the next word. If there is none SCIO stays low for a bit and a half or more,
;   and for as long as the host takes, and then rises for the MAK, from where the time counts again.
; - Without a SAK it lets go, gives the rest of the command back as dropped, and waits 601 us.
; - What the host is told waits on the tape. It goes out in a hold and after the command, because a mailbox that is full
;   could bend a bit. After 200 bytes without a hold or an end there is a hold to empty the tape.
; - Each store is made twice, for an understudy (docs/11-SEMANTICS.md, 9.1).
;
; Host (mailbox, context CTX), a word for each byte:
;   host -> chip: [7:0] the byte, [8] first of a command, [9] last, [10] read, [11] standby pulse before the header
;   chip -> host: [7:0] the byte, [8] SAK seen, [9] dropped, because an earlier byte got no SAK
.default CTX, 0
.default CLK_KHZ, 25000
.default PIN_SCIO, 0
.default BIT_KHZ, 50
.equ S, 1 << PIN_SCIO
.equ H, CLK_KHZ // (2 * BIT_KHZ)
.equ FRAC, ((CLK_KHZ % (2 * BIT_KHZ)) << 32) // (2 * BIT_KHZ)
.equ QS, H // 2 + 2             ; a quarter of a bit; a SAMPLE sees the pin two ticks earlier
.equ T_HDR, (6 * CLK_KHZ + 999) // 1000
.equ T_GAP, (11 * CLK_KHZ + 999) // 1000
.equ T_STANDBY, (601 * CLK_KHZ + 999) // 1000
.equ LAT, 32
.equ MOST, 200                  ; words on the tape
.equ LAST, 0x200
.equ RD, 0x400
.equ STANDBY, 0x800
.assert 10 <= BIT_KHZ <= 100, 10 to 100 kHz
.assert H >= 120, a half bit is too short at this clock
.entry CTX, main
.own PIN_SCIO, CTX

; r0: the fraction of a tick in a half bit. r1: at hand. r2: the fraction so far. r3: words on the tape, from 0.
; r4: the next word. r5: a byte on its way. sh: the word of the byte on the line.
main:
    ADDT  40
    EMIT  S, S, 0
    MOVI  r0, FRAC & 0xFFFF
    MOVHI r0, FRAC >> 16
    MOVI  r3, 0
command:
    POP   r4
    RDTIME r1
    SETT  r1
    TSTI  r4, STANDBY
    JZ    header
    ADDT  T_STANDBY
header:
    ADDT  LAT
    EMIT  S, 0, S
    ADDT  T_HDR
    MOVI  r2, 0
    MOVI  r5, 0
    MOVHI r5, 0x5580            ; 55 and a MAK
    LDLC  9
hbit:
    SHL   r5, 1
    JC    hbit1
    EMIT  S, S, S
    ADDT  H
.if FRAC > 0
    ADD   r2, r0
    JNC   f1
    ADDT  1
f1:
.endif
    EMIT  S, 0, S
    JMP   hbitn
hbit1:
    EMIT  S, 0, S
    ADDT  H
.if FRAC > 0
    ADD   r2, r0
    JNC   f2
    ADDT  1
f2:
.endif
    EMIT  S, S, S
hbitn:
    ADDT  H
.if FRAC > 0
    ADD   r2, r0
    JNC   f3
    ADDT  1
f3:
.endif
    DJNZ  hbit
    EMIT  S, S, 0               ; nobody answers
    ADDT  H
.if FRAC > 0
    ADD   r2, r0
    JNC   f4
    ADDT  1
f4:
.endif
    ADDT  H
.if FRAC > 0
    ADD   r2, r0
    JNC   f5
    ADDT  1
f5:
.endif
    MOV   r5, r4
    SHL   r5, 24
    LDLC  8

; ---- a byte: r4 its word, r5 the byte on top, lc 8, tmr its first bit
byte:
    LDSH  r4
    TSTI  r4, RD
    JNZ   read
wbit:
    SHL   r5, 1
    JC    wbit1
    EMIT  S, S, S
    ADDT  H
.if FRAC > 0
    ADD   r2, r0
    JNC   f6
    ADDT  1
f6:
.endif
    EMIT  S, 0, S
    JMP   wbitn
wbit1:
    EMIT  S, 0, S
    ADDT  H
.if FRAC > 0
    ADD   r2, r0
    JNC   f7
    ADDT  1
f7:
.endif
    EMIT  S, S, S
wbitn:
    ADDT  H
.if FRAC > 0
    ADD   r2, r0
    JNC   f8
    ADDT  1
f8:
.endif
    DJNZ  wbit
    JMP   mak
read:                           ; SCIO has been free since the SAK bit before
    ADDT  H
.if FRAC > 0
    ADD   r2, r0
    JNC   f9
    ADDT  1
f9:
.endif
    ADDT  QS
    SAMPLE PIN_SCIO, MSB
    ADDT  H - QS
.if FRAC > 0
    ADD   r2, r0
    JNC   f10
    ADDT  1
f10:
.endif
    DJNZ  read

mak:
    STSH  r1
    TSTI  r1, LAST
    JNZ   nomak
    EMIT  S, 0, S
    WAITT
    STSH  r5
    TSTI  r5, RD
    JNZ   mak1
    SHL   r5, 24
    SHR   r5, 24
    JMP   mak1n
mak1:
    GETI  r5                    ; every bit of it has been read by now
mak1n:
    RXREADY
    JZ    hold
    CMPI  r3, MOST
    JNC   hold
    POP   r4
    ADDT  H
.if FRAC > 0
    ADD   r2, r0
    JNC   f11
    ADDT  1
f11:
.endif
rise:
    EMIT  S, S, S
    ADDT  H
.if FRAC > 0
    ADD   r2, r0
    JNC   f12
    ADDT  1
f12:
.endif
    EMIT  S, S, 0
.if FRAC > 0                    ; all of the bit's fractions at its start: after the samples the time is always the same
    ADD   r2, r0
    JNC   f13
    ADDT  1
f13:
    ADD   r2, r0
    JNC   f14
    ADDT  1
f14:
.endif
    ADDT  QS
    SAMPLE PIN_SCIO, MSB
    ADDT  H
    SAMPLE PIN_SCIO, MSB
    ADDI  r5, 0x100             ; as if there is a SAK
    STT   r5, r3, 0
    STT   r5, r3, 0
    ADDI  r3, 1
    MOV   r1, r4
    SHL   r1, 24
    LDLC  8
    WAITT                       ; GETI would wait as well, but escert can bound this
    ADDT  H - QS
    MOV   r5, r1
    GETI  r1                    ; [1] at a quarter, [0] at three quarters
    CMPI  r1, 1
    JZ    byte
    JMP   nosak
hold:
    ADDT  3 * H + 2
    WAITT
    CALL  tell
    POP   r4
    RDTIME r1
    ADDI  r1, LAT
    SETT  r1
    MOVI  r2, 0
    JMP   rise

nomak:
    EMIT  S, S, S
    WAITT
    STSH  r5
    TSTI  r5, RD
    JNZ   mak2
    SHL   r5, 24
    SHR   r5, 24
    JMP   mak2n
mak2:
    GETI  r5                    ; every bit of it has been read by now
mak2n:
    ADDT  H
.if FRAC > 0
    ADD   r2, r0
    JNC   f15
    ADDT  1
f15:
.endif
    EMIT  S, 0, S
    ADDT  H
.if FRAC > 0
    ADD   r2, r0
    JNC   f16
    ADDT  1
f16:
.endif
    EMIT  S, S, 0
.if FRAC > 0                    ; all of the bit's fractions at its start: after the samples the time is always the same
    ADD   r2, r0
    JNC   f17
    ADDT  1
f17:
    ADD   r2, r0
    JNC   f18
    ADDT  1
f18:
.endif
    ADDT  QS
    SAMPLE PIN_SCIO, MSB
    ADDT  H
    SAMPLE PIN_SCIO, MSB
    ADDI  r5, 0x100             ; as if there is a SAK
    STT   r5, r3, 0
    STT   r5, r3, 0
    ADDI  r3, 1
    WAITT
    GETI  r1
    CMPI  r1, 1
    JNZ   nosak
    ADDT  H - QS + T_GAP
    WAITT
    CALL  tell
    JMP   command

; ---- no SAK: nothing is due any more
nosak:
    LDT   r5, r3, 255           ; the last word had a SAK in it
    SHL   r5, 24
    SHR   r5, 24
    STT   r5, r3, 255
    STT   r5, r3, 255
    MOV   r5, r4
    CALL  tell
    MOV   r4, r5
    STSH  r1
    TSTI  r1, LAST
    JNZ   dropped
drop:
    MOV   r5, r4
    SHL   r5, 24
    SHR   r5, 24
    ADDI  r5, 0x200
    PUSH  r5
    TSTI  r4, LAST
    JNZ   dropped
    POP   r4
    JMP   drop
dropped:
    RDTIME r1
    SETT  r1
    ADDT  T_STANDBY
    WAITT
    JMP   command

; ---- everything on the tape to the host. Uses r4
tell:
    MOVI  r1, 0
tell1:
    CMP   r1, r3
    JZ    told
    LDT   r4, r1, 0
    PUSH  r4
    ADDI  r1, 1
    JMP   tell1
told:
    MOVI  r3, 0
    RET
