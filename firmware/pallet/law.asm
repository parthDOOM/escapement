; A speed regulator beside the controller's end of Pallet (controller.asm): reads the answer of each beat, sends the
; drive for a later one. PI, in 32-bit integers:
;
;   e = REF - speed        INT = INT + e        drive = 2^KP * e + INT / 2^KI, held to 0..65535
;
; While the drive is held at a limit INT stays as it was, so it cannot grow beyond 2^24 however long the motor falls
; short. After a beat without an answer the regulator goes on with the last speed.
;
; It works from a fixed tick of each beat, so a copy that starts beside a running one falls in step with it, and it keeps
; INT, REF and the beat's number on the tape, where that copy finds them. Each store is made twice: a stop between the
; two copies' ticks can lose one (docs/32-UNDERSTUDY.md).
;
; The word sent: [15:0] drive, [23:16] number of the beat, [25] its lowest bit, for the far end's pin 1, and [31:26] the
; drive's top six bits, for its pins 7 to 2: six resistors make a level of them.
;
; Host (POP): a new REF, 0 to 65535.

.default CTX, 2
.default KP, 1
.default KI, 6
.equ BEAT, 750
.equ CMD, 0x00
.equ GOOD, 0x10
.equ BEATAT, 0x11
.equ REF, 0x18
.equ INT, 0x19
.equ SEQ, 0x1A
.equ START, 760                   ; from the beat's tick to the work. BEATAT is there by 716, and both copies have seen it by 746

.entry CTX, main

main:
    MOVI  r3, 0
    MOVI  r5, 0
    MOVHI r5, 0x8000
    LDT   r4, r3, BEATAT
beat:
    LDT   r0, r3, BEATAT
    CMP   r0, r4
    JZ    beat
    MOV   r4, r0
    SETT  r0
    ADDT  START
    WAITT                         ; both copies of a pair are in step from here
    RXREADY
    JZ    same
    POP   r1
    SHL   r1, 16
    SHR   r1, 16
    STT   r1, r3, REF
    STT   r1, r3, REF
same:
    LDT   r1, r3, REF
    LDT   r2, r3, GOOD
    SHL   r2, 16
    SHR   r2, 16
    SUB   r1, r2                  ; e
    LDT   r2, r3, INT
    ADD   r2, r1
    SHL   r1, KP
    MOV   r0, r2
    ADD   r0, r5                  ; INT / 2^KI for either sign: 2^31 more, shifted, 2^(31 - KI) less
    SHR   r0, KI
    ADD   r1, r0
    MOVI  r0, 0
    MOVHI r0, 0x8000 >> KI
    SUB   r1, r0                  ; drive
    MOV   r0, r1
    SHR   r0, 16
    JZ    fits
    TSTI  r0, 0x8000
    JZ    high
    MOVI  r1, 0
    JMP   send
high:
    MOVI  r1, 0xFFFF
    JMP   send
fits:
    STT   r2, r3, INT
    STT   r2, r3, INT
send:
    LDT   r0, r3, SEQ
    ADDI  r0, 1
    STT   r0, r3, SEQ
    STT   r0, r3, SEQ
    MOV   r2, r0
    SHL   r2, 24
    SHR   r2, 8
    OR    r2, r1
    SHL   r0, 31
    SHR   r0, 6
    OR    r2, r0
    SHR   r1, 10
    SHL   r1, 26
    OR    r2, r1
    STT   r2, r3, CMD             ; long after this beat's frame has gone, long before the next one's
    STT   r2, r3, CMD
    JMP   beat
