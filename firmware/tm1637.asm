; TM1637 controller: the chip drives the two-wire interface of a TM1637 LED driver with key
; scan, byte by byte as the host asks, so the host composes every transfer the datasheet
; shows: the data command, the address command and display data (auto increment or fixed
; address), display control, and the key read. Reference: Titan Micro Electronics, TM1637
; datasheet V2.4: "Interface interpretation" (START: DIO falls while CLK is high; STOP: DIO
; rises while CLK is high; DIO changes only while CLK is low; ACK: the TM1637 pulls DIO low at
; the falling edge of the 8th clock and lets it go at the end of the 9th), the pin table (data
; in and out at CLK's rising edge), the key read ("the clock frequency should be less than
; 250K"), and the timing characteristics (PWCLK >= 400 ns, tSETUP >= 100 ns, tHOLD >= 100 ns,
; tWAIT >= 1 us from CLK up to CLK down, Fmax 500 kHz; DIO from the TM1637 0 to 300 ns after
; CLK falls, tPLZ and tPZL).
;
; Host (mailbox, context CTX), one word a byte:
;   [7:0] the byte to send, LSB first; [8] START before it; [9] STOP after it;
;   [10] read: the TM1637 sends the byte (the key byte after the read command 42H), DIO let
;        go for all of it ([7:0] ignored).
; Each word is answered by one word: [7:0] the line in the byte's 8 clocks (the key byte, or
; the byte sent), [8] the line in the 9th clock (0: the TM1637 acknowledged).
;
; CLK runs at BIT_KHZ at most, one rate for every byte, under 250 kHz so the key read keeps
; its limit. Each clock is a period of 2H ticks that starts with CLK falling at T: DIO takes
; the bit at T + D, the middle of the low phase (setup H - D, hold D, both 1 us and more), CLK
; rises at T + H, the line is sampled at T + 2H - 1, at the end of the high phase, 2H - 1
; ticks after the TM1637 changed DIO. Every high and low phase is H ticks, 2 us and more, so
; PWCLK and tWAIT hold. Between bytes CLK rests low; between transfers both lines rest high.
;
; Registers: r0 the host's word; r1 the bits out, then the reply; r2 a time.

.default CTX, 0
.default CLK_KHZ, 25000
.default BIT_KHZ, 100                    ; CLK at most this fast
.default PIN_CLK, 0
.default PIN_DIO, 1
.equ H, (CLK_KHZ + 2 * BIT_KHZ - 1) // (2 * BIT_KHZ)   ; half a CLK period, ticks (rounded up)
.equ D, H // 2                           ; DIO changes D ticks after CLK falls
.equ CLK, 1 << PIN_CLK
.equ DIO, 1 << PIN_DIO
.equ LEAD, 24
.assert H * 500 > CLK_KHZ, "CLK must stay under 250 kHz (the key read)"
.assert H >= 19, a half period of 19 ticks or more: below it the bit loop falls behind its edges (H = 18 refuted)

.entry CTX, main
.own   PIN_CLK, CTX
.own   PIN_DIO, CTX
.od    PIN_DIO

main:
    ADDT  40
    EMIT  CLK | DIO, CLK | DIO, CLK | DIO    ; CLK high, DIO let go: idle
word:
    POP   r0
    MOVI  r1, 0x1FF                      ; a read: DIO let go for all 9 clocks
    TSTI  r0, 0x400
    JNZ   go
    MOV   r1, r0                         ; a send: the byte, then the 9th clock let go
    SHL   r1, 24
    SHR   r1, 24
    ADDI  r1, 0x100
go:
    LDSH  r1
    LDLC  9
    WAITT                                ; the last edge is past: take the timeline up
    RDTIME r2
    ADDI  r2, LEAD
    SETT  r2
    TSTI  r0, 0x100
    JZ    clock
    EMIT  CLK | DIO, CLK | DIO, CLK | DIO    ; START: CLK high, DIO let go (as they are when idle),
    ADDT  H
    EMIT  DIO, 0, DIO                    ; then DIO falls while CLK is high
    ADDT  H
clock:
    EMIT  CLK, 0, CLK                    ; T: CLK falls
    ADDT  D
    EMITX DIO, LSB, DIO                  ; T + D: the bit (1 lets go)
    ADDT  H - D
    EMIT  CLK, CLK, CLK                  ; T + H: CLK rises, the TM1637 takes the bit
    ADDT  H - 1
    SAMPLE PIN_DIO, LSB                  ; T + 2H - 1: the line
    ADDT  1
    DJNZ  clock
    EMIT  CLK, 0, CLK                    ; the end of the 9th clock: the TM1637 lets go
    TSTI  r0, 0x200
    JZ    rest
    ADDT  D
    EMIT  DIO, 0, DIO                    ; STOP: DIO low while CLK is low,
    ADDT  H - D
    EMIT  CLK, CLK, CLK                  ; CLK high,
    ADDT  H
    EMIT  DIO, DIO, DIO                  ; then DIO let go while CLK is high
rest:
    ADDT  H                              ; H ticks at least before the next edge
    GETI  r1                             ; the 9 samples, the first in bit 23
    SHR   r1, 23
    PUSH  r1
    JMP   word
