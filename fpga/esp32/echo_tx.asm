; The sending half of a UART echo: context 1 (uart_rx.asm, its PUSH replaced by a store) puts each byte it receives on the tape as
; 0x200 | byte (0x100 more if the stop bit was missing) in a ring of 256 words; this context sends them on in order and clears each.
; While bytes are waiting they go out back to back.
.default CTX, 0
.default PIN, 0
.default CLK_KHZ, 25000
.default BAUD, 115200
.equ BIT, (CLK_KHZ * 1000 + BAUD // 2) // BAUD
.assert BIT >= 50, a next byte must be ready before the last one is out
.equ TX, 1 << PIN
.entry CTX, main
.own PIN, CTX
main:
    ADDT  16
    EMIT  TX, TX, TX
    MOVI  r4, 0
    MOVI  r5, 0
idle:                              ; nothing is waiting: let the last byte end, then look again and again
    WAITT
poll:
    LDT   r0, r4, 0
    TSTI  r0, 0x200
    JZ    poll
    RDTIME r1
    ADDI  r1, 64
    SETT  r1
send:                              ; tmr = where this byte begins
    STT   r5, r4, 0
    ADDI  r4, 1
    SHL   r0, 24
    SHR   r0, 23                   ; start bit, eight data bits, then a one
    ADDI  r0, 0x200
    LDSH  r0
    LDLC  10
bit:
    EMITX TX, LSB, TX
    ADDT  BIT
    DJNZ  bit
    LDT   r0, r4, 0                ; the next byte, while this one still goes out
    TSTI  r0, 0x200
    JNZ   send
    JMP   idle
