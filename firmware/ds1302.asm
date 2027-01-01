; DS1302: the clock and RAM chip on three wires, as a microcontroller sees it. Held-out round 3, written 2027-01-01 from
; the brief heldout/round3/briefs/ds1302.md (Maxim Integrated, DS1302 datasheet of 3/15, AC characteristics at 2.0 V).
;
;   pin PIN_CE (0)     in
;   pin PIN_SCLK (1)   in: up to 500 kHz, high and low for 1 us or more each
;   pin PIN_IO (2)     in, and out while a byte is read. All three pulled down on the board
; Context CTX (0), paired: context CTX ^ 2 stays off. Clock CLK_KHZ: 40 to 50 MHz.
;
; What it does:
; - The registers are tape words: 0 to 8 the clock's, 32 to 62 the RAM. They start as 0. The clock does not advance.
; - Every wait is a poll of CE and SCLK together, ten ticks a turn, so that CE may fall at any moment.
; - A command is known after seven bits. What it asks for is made ready before the eighth, which is always 1.
; - Read: a bit is on IO at most 25 ticks after SCLK fell, and stays until the next. After CE fell IO is let go within 40.
; - Write: a byte is stored at its eighth rise, and nobody can look at it before CE has fallen. A clock burst is kept in
;   tape words 16 to 23 and copied when its eighth byte is complete.
; - Every store is made twice, so that an understudy which drives and is stopped on a store does not lose it.
;
; Host (mailbox, context CTX), served while CE is low:
;   host -> chip: [31] = 1: set register [13:8] to [7:0], whatever the write protection says
;   chip -> host: [13:8] register, [7:0] value, for each byte written. A RAM byte is lost if two words are still unread.
;                 The eight of a clock burst wait for room, but what is left of them is dropped at the next write.
.default CTX, 0
.default CLK_KHZ, 40000
.default PIN_CE, 0
.default PIN_SCLK, 1
.default PIN_IO, 2
.equ CE, 1 << PIN_CE
.equ SCLK, 1 << PIN_SCLK
.equ IO, 1 << PIN_IO
.equ CONTROL, 7
.equ RAM, 32
.equ RAM_END, 63
.equ BUF, 16
.equ LAT, 7                     ; RDTIME, ADDI, SETT, EMIT: 6 ticks, and the deadline one ahead
.equ NONE, 8
.assert 40000 <= CLK_KHZ <= 50000, 40 to 50 MHz
.entry CTX, ignore
.pair CTX
.own PIN_IO, CTX
.tape 0, 0, 0, 0, 0, 0, 0, 0, 0, 0
.tape BUF, 0, 0, 0, 0, 0, 0, 0, 0
.tape RAM, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0
.tape RAM + 16, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0

; r0: 0. r1: the pins as last seen. r2: the byte that comes in, or a time. r3: at hand. r4: [7:0] the register, [16] burst.
; r5: the next register of a clock burst to tell the host, NONE: nothing.

; ---- a transfer that has nothing more to say: until CE is low
ignore:
    MOVI  r0, 0
    MOVI  r5, NONE
skip:
    GETP  r1
    TSTI  r1, CE
    JNZ   skip

; ---- CE is low. One thing for the host at a time: the longest turn is under 2 us, and the first clock is 4 us away
idle:
    GETP  r1
    TSTI  r1, CE
    JNZ   command
    CMPI  r5, NONE
    JZ    given
    TXREADY
    JZ    given
    LDT   r2, r5, BUF
    MOV   r3, r5
    SHL   r3, 8
    OR    r3, r2
    PUSH  r3
    ADDI  r5, 1
    JMP   idle
given:
    RXREADY
    JZ    idle
    POP   r2
    MOV   r3, r2
    SHL   r3, 1
    JNC   idle
    SHL   r3, 17
    SHR   r3, 26                ; the register
    SHL   r2, 24
    SHR   r2, 24
    CMPI  r3, 9
    JC    set
    CMPI  r3, RAM
    JC    idle
    CMPI  r3, RAM_END
    JZ    idle
set:
    CMPI  r3, CONTROL
    JNZ   set1
    SHR   r2, 7
    SHL   r2, 7
set1:
    STT   r2, r3, 0
    STT   r2, r3, 0
    JMP   idle

; ---- the command
command:
    MOVI  r2, 0
    LDLC  7
    CALL  rx                    ; [7] RAM, [6:2] the register, [1] read
    MOV   r4, r2
    SHR   r4, 2                 ; RAM registers are 32 on
    TSTI  r2, 2
    JNZ   read
    LDLC  1
    CALL  rx                    ; [7] the last bit
    TSTI  r2, 0x80
    JZ    skip
    CMPI  r4, CONTROL
    JZ    control
    LDT   r3, r0, CONTROL
    TSTI  r3, 0x80
    JNZ   skip                  ; write protected
    CMPI  r4, 31
    JZ    clocks
    CMPI  r4, RAM_END
    JZ    rams
    CMPI  r4, 9
    JC    one
    CMPI  r4, RAM
    JC    skip                  ; no such register
one:
    LDLC  8
    CALL  rx
    CALL  keep
    JMP   skip
control:
    LDLC  8
    CALL  rx
    SHR   r2, 7
    SHL   r2, 7
    CALL  keep
    JMP   skip
rams:
    MOVI  r4, RAM
ram:
    LDLC  8
    CALL  rx
    CALL  keep
    ADDI  r4, 1
    CMPI  r4, RAM_END
    JNZ   ram
    JMP   skip

clocks:
    MOVI  r4, 0
clock:
    LDLC  8
    CALL  rx
    STT   r2, r4, BUF
    STT   r2, r4, BUF
    MOVI  r5, NONE              ; what was left to tell is gone
    ADDI  r4, 1
    CMPI  r4, 8
    JNZ   clock
    SHR   r2, 7                 ; the last is the control register
    SHL   r2, 7
    STT   r2, r0, BUF + CONTROL
    STT   r2, r0, BUF + CONTROL
    MOVI  r4, 0
copy:
    LDT   r2, r4, BUF
    STT   r2, r4, 0
    STT   r2, r4, 0
    ADDI  r4, 1
    CMPI  r4, 8
    JNZ   copy
    MOVI  r5, 0
    JMP   skip

; ---- store r2 in register r4 and tell the host
keep:
    STT   r2, r4, 0
    STT   r2, r4, 0
    MOVI  r5, NONE
    MOV   r3, r4
    SHL   r3, 8
    OR    r3, r2
    TXREADY
    JZ    kept
    PUSH  r3
kept:
    RET

; ---- lc bits into r2 from the top of its low byte, each at a rise. CE low: the transfer is over
rx:
    GETP  r1
    TSTI  r1, CE
    JZ    idle
    TSTI  r1, SCLK
    JNZ   rx
high:
    GETP  r1
    TSTI  r1, SCLK
    JNZ   bit
    TSTI  r1, CE
    JNZ   high
    JMP   idle
bit:
    SHR   r2, 1
    TSTI  r1, IO
    JZ    zero
    ADDI  r2, 0x80
zero:
    DJNZ  rx
    RET

; ---- read: the byte goes into sh while the last bit of the command comes
read:
    CMPI  r4, 31
    JZ    burst
    CMPI  r4, RAM_END
    JZ    burst
load:
    LDT   r3, r4, 0
    LDSH  r3
    LDLC  8
down:                           ; the seventh clock is still high
    GETP  r1
    TSTI  r1, CE
    JZ    idle
    TSTI  r1, SCLK
    JNZ   down
up:
    GETP  r1
    TSTI  r1, SCLK
    JNZ   fall
    TSTI  r1, CE
    JNZ   up
    JMP   free
fall:
    GETP  r1
    TSTI  r1, SCLK
    JZ    fell
    TSTI  r1, CE
    JNZ   fall
free:
    RDTIME r2
    ADDI  r2, LAT
    SETT  r2
    EMIT  IO, 0, 0
    JMP   idle
burst:
    SHR   r4, 5
    SHL   r4, 5                 ; register 0 or 32
    MOVHI r4, 1
    JMP   load
fell:
    RDTIME r2
    ADDI  r2, LAT
    SETT  r2
    EMITX IO, LSB, IO
    DJNZ  up
    MOV   r2, r4
    SHR   r2, 16
    ADD   r4, r2
    LDT   r3, r4, 0
    LDSH  r3
    LDLC  8
    JMP   up
