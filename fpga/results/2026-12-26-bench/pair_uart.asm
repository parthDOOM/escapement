; A UART that never pauses, on pin 0, 8N1 at CLK_KHZ / BIT: a byte starts at every tick that is a multiple of 4096, and which byte
; it is follows from that tick. So a copy that starts at any time is in step from its second byte on: the endurance bench
; (pairbench.py) stops, restarts and swaps the copies while the receiver checks that no byte is missing, doubled or changed.
.entry 0, main
.own 0, 0
.default BIT, 217                  ; 115,200 baud at 25 MHz
.assert 10 * BIT < 4000, a byte does not fit its 4096 ticks
main:
    NOP
    RDTIME r5
    SHR   r5, 12
    ADDI  r5, 2                    ; the byte after the next one
    MOV   r1, r5
    SHL   r1, 12
    SETT  r1                       ; its tick, 4096 to 8192 ahead
byte:
    MOV   r0, r5                   ; tick / 4096: the byte is n * 73 + 11, low 8 bits
    SHL   r0, 6
    MOV   r1, r5
    SHL   r1, 3
    ADD   r0, r1
    ADD   r0, r5
    ADDI  r0, 11
    SHL   r0, 24
    SHR   r0, 23                   ; start bit 0, then the byte, then ones
    ADDI  r0, 0x200
    LDSH  r0
    LDLC  10
bit:
    EMITX 1, LSB, 1
    ADDT  BIT
    DJNZ  bit
    ADDI  r5, 1
    WAITT                          ; the byte is out before the next is made
    ADDT  4096 - 10 * BIT
    JMP   byte
