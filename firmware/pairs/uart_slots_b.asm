; UART transmitter in slots (uart-slots.md), program B: 8N1 at 115200 baud, one frame to a slot of the tick counter.
;
; Choices:
; - The frame is ten equal bits of `sh`, start and stop bit included, so one counted loop queues every edge.
; - A tick in uart-slots.md is the tick on which the pin shows the level. A DRIVE shows one tick after its deadline
;   (docs/11 6.3), so every deadline is SHOWS earlier than the tick in the table.
; - The first slot is found by rounding the tick up to the end of its slot, one bit of the counter at a time. Every
;   path then adds constants, which escert can follow. After that tmr goes from slot to slot by ADDT and no tick is
;   compared or kept, so the wrap of the counter needs no care.
; - The code takes nothing from the phase of its commit slots, so it is right in any context, as an understudy too.
; Registers: r0 the word (at the start: the tick), r1 the stop bit.

.default CTX, 0
.default PIN_TX, 0
.default CLK_KHZ, 25000

.equ BIT, (CLK_KHZ * 1000 + 57600) // 115200
.if CLK_KHZ > 45000
.equ SLOT, 8192
.else
.equ SLOT, 4096
.endif
.equ START, 128                 ; the start bit, from the slot's first tick
.equ SHOWS, 1                   ; from a deadline to the pin
.equ FIRST, START - SHOWS       ; the first deadline of a frame, from T
.equ REST, SLOT - FIRST - 10 * BIT      ; from the end of the stop bit to the next slot
.equ AHEAD, 192                 ; more than the ticks from `start` to the first EMIT, 43 instructions at most
.equ TX, 1 << PIN_TX

.assert 10000 <= CLK_KHZ <= 50000, CLK_KHZ is 10000 to 50000
.assert 0 <= PIN_TX <= 7, PIN_TX is a logical pin
.assert REST > 0, the frame does not fit its slot

.own PIN_TX, CTX
.entry CTX, start

; tmr = the last tick of the slot that holds now + AHEAD: set every bit below SLOT that is 0.
start:  RDTIME r0
        ADDI  r0, AHEAD
        SETT  r0
        TSTI  r0, 1
        JNZ   s1
        ADDT  1
s1:     TSTI  r0, 2
        JNZ   s2
        ADDT  2
s2:     TSTI  r0, 4
        JNZ   s3
        ADDT  4
s3:     TSTI  r0, 8
        JNZ   s4
        ADDT  8
s4:     TSTI  r0, 16
        JNZ   s5
        ADDT  16
s5:     TSTI  r0, 32
        JNZ   s6
        ADDT  32
s6:     TSTI  r0, 64
        JNZ   s7
        ADDT  64
s7:     TSTI  r0, 128
        JNZ   s8
        ADDT  128
s8:     TSTI  r0, 256
        JNZ   s9
        ADDT  256
s9:     TSTI  r0, 512
        JNZ   s10
        ADDT  512
s10:    TSTI  r0, 1024
        JNZ   s11
        ADDT  1024
s11:    TSTI  r0, 2048
        JNZ   s12
        ADDT  2048
s12:
.if SLOT == 8192
        TSTI  r0, 4096
        JNZ   s13
        ADDT  4096
s13:
.endif
        EMIT  TX, TX, TX        ; deadline T - SHOWS: the line is driven high from the first slot's tick T
        ADDT  SHOWS
        MOVI  r1, 1 << 9        ; the stop bit, above the start bit and eight data bits

; Here tmr = T, the next slot, and everything queued is due before it.
slot:   WAITT
        RXREADY                 ; the one look at the mailbox: the first commit slot after the WAITT's
        JZ    empty
        POP   r0                ; the word is there, so no wait: gone by T + 15
        SHL   r0, 1             ; bit 0, the start bit, is 0
        OR    r0, r1            ; bit 9 is 1, whatever was in the word; bits 10 up are never sent
        LDSH  r0
        LDLC  10
        ADDT  FIRST
bit:    EMITX TX, LSB, TX
        ADDT  BIT
        DJNZ  bit
        ADDT  REST
        JMP   slot
empty:  ADDT  SLOT
        JMP   slot
