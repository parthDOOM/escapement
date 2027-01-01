; Transmitter of an NFC reader at 106 kbit/s (ISO 14443 type A, ECMA-340): switches a 13.56 MHz field off for the short
; pauses that carry the data to a card. Held-out round 3, written 2027-01-01 from the brief heldout/round3/briefs/nfca.md
; (ECMA-340, second edition, 9.2.1, 11.2.1 and annex A).
;
;   pin PIN_MOD (0)   out, push-pull: high during a pause
; Context CTX (0). Clock CLK_KHZ (25 MHz; 20 to 50 MHz). PAUSE_NS (2,500; 2,000 to 3,000): the length of a pause.
;
; What it does:
; - A bit is 128 / 13.56 MHz. The program steps in half bits, whose fractions of a tick are carried on over the frame, and
;   rounds each place to the nearest tick.
; - A 1 has its pause in the middle. A 0 has one at its start unless a 1 came before it. The start bit is such a 0.
; - The CRC takes a step in each bit. The parity comes from a count of the ones.
; - When a byte's parity bit begins it looks for the next word. If there is none the frame ends there: a 0, a bit without a
;   pause, no CRC. Words up to the one marked last are then dropped.
; - After a frame of up to four bytes it waits 423 us, after a longer one 88 us. So frames start 516.2 us apart or more, and
;   86.4 us or more lie between them. Then the host is told and the next word is taken.
;
; Host (mailbox, context CTX):
;   host -> chip: [7:0] a byte, [8] a short frame of 7 bits, [9] last byte, [10] the CRC after it
;   chip -> host: one word for each frame: [8:0] the bytes sent with the CRC (1 for a short frame), [31] = 1: a byte was late
.default CTX, 0
.default CLK_KHZ, 25000
.default PIN_MOD, 0
.default PAUSE_NS, 2500
.equ MOD, 1 << PIN_MOD
.equ H, 64 * CLK_KHZ // 13560     ; half a bit
.equ FRAC, ((64 * CLK_KHZ % 13560) << 32) // 13560
.equ L, (PAUSE_NS * CLK_KHZ + 500000) // 1000000
.equ T_LONG, (88 * CLK_KHZ + 999) // 1000
.equ T_SHORT, (423 * CLK_KHZ + 999) // 1000
.equ LAT, 80
.equ SHORT, 0x100
.equ LAST, 0x200
.equ CRC, 0x400
.equ ONE, 0x200                   ; one of the ones in r0
.assert 20000 <= CLK_KHZ <= 50000, 20 to 50 MHz
.assert 2000 <= PAUSE_NS <= 3000, a pause of 2 to 3 us
.entry CTX, main
.own PIN_MOD, CTX

; r0: [8:0] the bytes so far, above them the ones. r1: at hand. r2: the fraction of a tick so far. r3: the CRC.
; r4: the word that is sent. r5: its bits, the next at the bottom. sh: the bit before was a 1.
main:
    ADDT  40
    EMIT  MOD, 0, MOD
next:
    POP   r4
    RDTIME r1
    ADDI  r1, LAT
    SETT  r1
    MOVI  r2, 0
    MOVHI r2, 0x8000              ; half a tick: to the nearest
    MOVI  r3, 0x6363
    MOVI  r0, 0
    MOVI  r5, 0
    LDSH  r5
    LDLC  1
    CALL  send                    ; the start bit
    TSTI  r4, SHORT
    JZ    byte
    MOV   r5, r4
    MOVI  r0, 1
    LDLC  7
    CALL  send
    MOVI  r3, 0
    JMP   end

byte:
    ADDI  r0, 1
    MOV   r5, r4
    SHL   r5, 24
    SHR   r5, 24
    XOR   r3, r5
    LDLC  8
data:
    SHR   r5, 1
    JC    data1
    STSH  r1
    TSTI  r1, 1
    JNZ   datas
    EMIT  MOD, MOD, MOD
    ADDT  L
    EMIT  MOD, 0, MOD
    WAITT
    ADDT  H - L
    JMP   dataz
datas:
    WAITT
    ADDT  H
dataz:
    MOVI  r1, 0
    LDSH  r1
    MOVI  r1, FRAC & 0xFFFF
    MOVHI r1, FRAC >> 16
    ADD   r2, r1
    JNC   dataa
    ADDT  1
dataa:
    ADDT  H
    JMP   datap
data1:
    WAITT
    ADDI  r0, ONE
    MOVI  r1, 1
    LDSH  r1
    MOVI  r1, FRAC & 0xFFFF
    MOVHI r1, FRAC >> 16
    ADD   r2, r1
    JNC   datab
    ADDT  1
datab:
    ADDT  H
    EMIT  MOD, MOD, MOD
    ADDT  L
    EMIT  MOD, 0, MOD
    ADDT  H - L
datap:
    ADD   r2, r1
    JNC   datac
    ADDT  1
datac:
    SHR   r3, 1
    JNC   datad
    MOVI  r1, 0x8408
    XOR   r3, r1
datad:
    DJNZ  data
    CALL  parity
    TSTI  r4, LAST
    JNZ   last
    RXREADY                       ; the parity bit has begun
    JZ    late
    POP   r4
    JMP   byte
last:
    TSTI  r4, CRC
    JZ    whole
    ADDI  r0, 1
    MOV   r5, r3                  ; its low byte
    LDLC  8
    CALL  send
    CALL  parity
    ADDI  r0, 1
    MOV   r5, r3
    SHR   r5, 8
    LDLC  8
    CALL  send
    CALL  parity
    JMP   whole
late:
    MOVI  r3, 0
    MOVHI r3, 0x8000
    JMP   end
whole:
    MOVI  r3, 0
end:                              ; r3: [31] = 1: late
    MOVI  r5, 0
    LDLC  1
    CALL  send                    ; the 0 at the end
    SHL   r0, 23
    SHR   r0, 23
    ADDT  2 * H + 1               ; and a bit without a pause
    CMPI  r0, 5
    JC    few
    ADDT  T_LONG
    JMP   wait
few:
    ADDT  T_SHORT
wait:
    WAITT
    OR    r0, r3
    PUSH  r0
    SHL   r3, 1
    JNC   next
drop:                             ; the rest of a frame that ended early
    POP   r4
    TSTI  r4, LAST
    JZ    drop
    JMP   next

; ---- the parity bit. With it all the ones so far are as odd as the number of bytes
parity:
    MOV   r5, r0
    SHR   r5, 9
    XOR   r5, r0
    LDLC  1
; lc bits from r5, the lowest first, the next from tick tmr. Each waits for its own start, or for the end of its pause
send:
    SHR   r5, 1
    JC    send1
    STSH  r1
    TSTI  r1, 1
    JNZ   sends
    EMIT  MOD, MOD, MOD
    ADDT  L
    EMIT  MOD, 0, MOD
    WAITT
    ADDT  H - L
    JMP   sendz
sends:
    WAITT
    ADDT  H
sendz:
    MOVI  r1, 0
    LDSH  r1
    MOVI  r1, FRAC & 0xFFFF
    MOVHI r1, FRAC >> 16
    ADD   r2, r1
    JNC   senda
    ADDT  1
senda:
    ADDT  H
    JMP   sendp
send1:
    WAITT
    ADDI  r0, ONE
    MOVI  r1, 1
    LDSH  r1
    MOVI  r1, FRAC & 0xFFFF
    MOVHI r1, FRAC >> 16
    ADD   r2, r1
    JNC   sendb
    ADDT  1
sendb:
    ADDT  H
    EMIT  MOD, MOD, MOD
    ADDT  L
    EMIT  MOD, 0, MOD
    ADDT  H - L
sendp:
    ADD   r2, r1
    JNC   sendc
    ADDT  1
sendc:
    DJNZ  send
    RET
