; UART TX, 8N1, BAUD (115200) at CLK_KHZ (25 MHz: 217 ticks/bit; 0.0064% rate error).
; Context 0 sends "U", "K", "!" and a newline on pin 0, then halts.
; Exact-tick output: every bit edge is a DRIVE event at an absolute deadline.
;
; The rate: ITU-T V.14 (03/93) 3 has a sender within +1% to -2.5% of nominal (the basic
; range). The bit is the nearest whole tick unless that is more than 1% fast, which the
; nearest tick can be below 50 ticks per bit (at 115200 baud, 532 clocks below 5.7 MHz);
; then it is one tick longer, the fewest ticks no more than 1% fast. That is inside the
; range from 29 ticks per bit; below, the asserts refuse a clock where no whole number of
; ticks is.

.default CLK_KHZ, 25000
.default BAUD, 115200
.equ NEAR, (CLK_KHZ * 1000 + BAUD // 2) // BAUD                     ; the nearest tick
.equ FAST, (CLK_KHZ * 100000 + 101 * BAUD - 1) // (101 * BAUD)      ; fewest within +1%
.equ BIT, NEAR + (FAST - NEAR) * (FAST > NEAR)
.assert CLK_KHZ * 100000 <= 101 * BAUD * BIT, "a rate no more than 1% fast (V.14 3)"
.assert CLK_KHZ * 1000000 >= 975 * BAUD * BIT, "a rate no more than 2.5% slow (V.14 3)"
.default ALLOW_LATE, 0      ; 1: build it below the floor anyway, to show the chip refusing the
                            ;    late edge (scripts/quickstart.py, the FPGA refusal bench)
.assert ALLOW_LATE | (BIT >= 20), a bit of 20 ticks or more: below it the byte loop falls behind its edges (escert certifies it from BIT = 20)
.default CTX, 0              ; module parameters (override with .equ uart_tx.CTX, ...)
.default PIN, 0
.equ TX, 1 << PIN

.entry CTX, start
.own   PIN, CTX

start:
    ADDT  16                  ; tmr = 16: first deadline comfortably after commit
    EMIT  TX, TX, TX          ; idle high
    ADDT  BIT
    MOVI  r1, 4               ; bytes to send
    MOVI  r2, 1
    MOVI  r0, 0x4B55          ; "U" (0x55) then "K" (0x4B)
    MOVHI r0, 0x0A21          ; then "!" (0x21), "\n" (0x0A)
next_byte:
    LDSH  r0
    EMIT  TX, 0, TX           ; start bit
    ADDT  BIT
    LDLC  8
bit:
    EMITX TX, LSB, TX         ; data bit (blocks while the FIFO is full)
    ADDT  BIT
    DJNZ  bit
    EMIT  TX, TX, TX          ; stop bit
    ADDT  BIT
    SHR   r0, 8
    SUB   r1, r2              ; one byte fewer to send (Z when done)
    JNZ   next_byte
    HALT
