; UART transmitter in slots (uart-slots.md), program A: escgen's uart_tx_gen, taken over by hand.
; The frame is the generated one. Its start is new: a slot's first tick in place of the word's arrival.

.default CTX, 0
.default PIN_TX, 0
.default CLK_KHZ, 25000                ; core clock in kHz
.equ BIT, (CLK_KHZ * 1000 + 57600) // 115200
.equ SHIFT, 12 + (CLK_KHZ > 45000)
.equ SLOT, 1 << SHIFT
.equ P_TX, 1 << PIN_TX
.equ PHASE, (CTX + 3) & 3              ; a context's commit ticks, modulo 4 (docs/11 3)
.assert CLK_KHZ >= 10000, the slowest clock of uart-slots.md
.assert 128 + 10 * BIT <= SLOT, a frame fits its slot

.own  PIN_TX, CTX
.entry CTX, main

main:
    RDTIME r3
    SETT  r3                          ; up to the slot's last tick, bit by bit: a sum of constants, so escert bounds it
    TSTI  r3, 4
    JNZ   up2
    ADDT  4
up2:
    TSTI  r3, 8
    JNZ   up3
    ADDT  8
up3:
    TSTI  r3, 16
    JNZ   up4
    ADDT  16
up4:
    TSTI  r3, 32
    JNZ   up5
    ADDT  32
up5:
    TSTI  r3, 64
    JNZ   up6
    ADDT  64
up6:
    TSTI  r3, 128
    JNZ   up7
    ADDT  128
up7:
    TSTI  r3, 256
    JNZ   up8
    ADDT  256
up8:
    TSTI  r3, 512
    JNZ   up9
    ADDT  512
up9:
    TSTI  r3, 1024
    JNZ   up10
    ADDT  1024
up10:
    TSTI  r3, 2048
    JNZ   up11
    ADDT  2048
up11:
.if SHIFT > 12
    TSTI  r3, 4096
    JNZ   up4096
    ADDT  4096
up4096:
.endif
    ADDT  SLOT + 4 - PHASE - 1        ; the slot after the next: the next can be too near
    EMIT  P_TX, P_TX, P_TX            ; idle levels, on the pin at T: a tick after the deadline
    ADDT  1                           ; T
slot:
    WAITT                             ; T
    RXREADY                           ; T + 4: a word for this slot?
    JZ    none
    POP   r0                          ; T + 12
    ADDT  127
    EMIT  P_TX, 0, P_TX               ; start, on the pin at T + 128
    ADDT  BIT
    LDSH  r0                          ; 8 bits, LSB first
    LDLC  8
bit1:
    EMITX P_TX, LSB, P_TX             ; data bit
    ADDT  BIT
    DJNZ  bit1
    EMIT  P_TX, P_TX, P_TX            ; stop
    ADDT  SLOT - 127 - 9 * BIT
    JMP   slot
none:
    ADDT  SLOT
    JMP   slot
