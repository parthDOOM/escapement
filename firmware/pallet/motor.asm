; A stand-in for a motor beside the far end of Pallet (node.asm): its speed follows the drive less a load, with a time
; constant of 2^TAU beats.
;
;   V = V + (256 * (drive - load) - V) / 2^TAU, not below 0        speed = V / 256
;
; The word answered: [15:0] speed, [23:16] the number of the command it follows.
;
; Host (POP): a new load, 0 to 65535.

.default CTX, 2
.default TAU, 7
.equ CMD, 0x00
.equ GOOD, 0x10
.equ COUNT, 0x14
.equ LOAD, 0x18

.entry CTX, main

main:
    MOVI  r3, 0
    MOVI  r5, 0                   ; V
    LDT   r4, r3, COUNT
beat:
    LDT   r0, r3, COUNT
    CMP   r0, r4
    JZ    beat
    MOV   r4, r0
    RDTIME r0
    SETT  r0
    RXREADY
    JZ    same
    POP   r1
    SHL   r1, 16
    SHR   r1, 16
    STT   r1, r3, LOAD
same:
    LDT   r1, r3, GOOD
    SHL   r1, 16
    SHR   r1, 16
    LDT   r2, r3, LOAD
    SUB   r1, r2
    SHL   r1, 8
    SUB   r1, r5
    MOVI  r2, 0
    MOVHI r2, 0x8000
    ADD   r1, r2
    SHR   r1, TAU
    SHR   r2, TAU
    SUB   r1, r2
    ADD   r5, r1
    MOV   r1, r5
    SHR   r1, 31
    JZ    turns
    MOVI  r5, 0
turns:
    MOV   r1, r5
    SHR   r1, 8
    LDT   r0, r3, GOOD
    SHL   r0, 8
    SHR   r0, 24
    SHL   r0, 16
    OR    r1, r0
    ADDT  300                     ; between two answers, always at the same place
    WAITT
    STT   r1, r3, CMD
    JMP   beat
