; SMBus host (controller) with Packet Error Checking, the 100 kHz class. Reference: System
; Management Bus (SMBus) Specification Version 3.2, 12 January 2022: the AC timing of Table 2
; (100 kHz class: fSMB 10 to 100 kHz, tLOW >= 4.7 us, tHIGH 4.0 to 50 us, tSU:DAT >= 250 ns,
; tHD:DAT >= 0, tHD:STA >= 4.0 us, tSU:STA >= 4.7 us, tSU:STO >= 4.0 us, tBUF >= 4.7 us,
; tTIMEOUT 25 to 35 ms, a controller's own clock extension tLOW:CEXT <= 10 ms a byte), the
; timeout rule of 4.2.2 and Note 3 (a controller that sees SCL held low past tTIMEOUT,MIN
; ends the message with a stop), and PEC (6.4.1.3: CRC-8, x^8 + x^2 + x + 1, over every byte
; of the message from the first START, addresses included, in the order the bits are sent,
; MSB first).
;
; Host (mailbox, context CTX): one word an operation, [11:8] the operation, [7:0] a byte:
;   1  START (a repeated START inside a message) and the address byte [7:0] (address and R/W)
;   2  write the byte [7:0]
;   3  read a byte, ACK it            4  read a byte, NACK it (the last)
;   5  write the PEC                  6  read the PEC, NACK it, and check it
;   7  STOP (no reply)
; Each operation but STOP is answered by one word: [7:0] the byte on the line, [8] the ACK
; bit's level (0 ACK, 1 NACK), [9] for 6, the PEC wrong. Also from the program:
;   0x400  a target held SCL low past 25 ms: the message is ended (a STOP once SCL is let
;          go), in place of the reply of the operation it happened in (or after a STOP)
;   0x800  inside a message no operation came within LATE_MS: the program ended the message
;          with a STOP, so its own clock extension stays under tLOW:CEXT. (In the middle of a
;          read the target may be sending a 0, which holds SDA down through that STOP: the
;          program then clocks it on until it lets SDA go, and sends a START and a STOP.)
;   0x1000 | byte  an operation other than START outside a message: ignored (0x1000
;          alone for an operation number that does not exist)
; With operations 1 to 7 the host composes every SMBus protocol with or without PEC; after a
; NACK it is the host's to send STOP.
;
; SCL and SDA are open drain. A byte is 9 clocks with one routine (xfer): the sender's bits,
; or 1s (let go) for the target's, then the ACK bit; SDA is sampled in every clock's high
; phase, so the routine returns the line as it was. Each clock: SDA changes T_DAT after SCL
; falls, SCL is let go T_LOW after it falls, the rise is watched for (a target may hold SCL
; low: clock stretching), and SCL falls T_HIGH after the rise was seen. After code of varying
; length the timeline is taken up again from now + LEAD, once the last fall has happened,
; which only lengthens a low phase.
;
; Registers: r0 the operation, the byte, the reply; r1 the PEC; r2 1 inside a message;
; r3 a time.

.default CTX, 0
.default CLK_KHZ, 25000
.default PIN_SCL, 0
.default PIN_SDA, 1
.default LATE_MS, 5                      ; the host's longest pause inside a message
.equ NS, CLK_KHZ                         ; ticks = (ns * NS + 999999) // 1000000, rounded up
.equ T_DAT, (400 * NS + 999999) // 1000000        ; SDA 400 ns after SCL falls
.equ T_LOW, (5200 * NS + 999999) // 1000000       ; tLOW 5.2 us (4.7)
.equ T_SMP0, (2400 * NS + 999999) // 1000000      ; SDA sampled 2.4 us into the high phase,
.equ T_SMP, T_SMP0 + (16 - T_SMP0) * (T_SMP0 < 16)   ; 16 ticks at least (3 instructions after the rise)
.equ T_HIGH0, (4800 * NS + 999999) // 1000000     ; tHIGH 4.8 us (4.0), from the seen rise,
.equ T_HIGH, T_HIGH0 + (T_SMP + 16 - T_HIGH0) * (T_HIGH0 < T_SMP + 16)  ; and 16 ticks past the sample
.equ T_HD_STA, (4400 * NS + 999999) // 1000000    ; 4.4 us (4.0)
.equ T_SU_STA, (4800 * NS + 999999) // 1000000    ; 4.8 us (4.7)
.equ T_SU_STO, (4400 * NS + 999999) // 1000000    ; 4.4 us (4.0)
.equ T_BUF, (5000 * NS + 999999) // 1000000       ; 5.0 us (4.7)
.equ TIMEOUT, 25 * CLK_KHZ                        ; 25 ms: tTIMEOUT,MIN
.equ LATE, LATE_MS * CLK_KHZ // 12                ; polls of 12 ticks
.equ SCL, 1 << PIN_SCL
.equ SDA, 1 << PIN_SDA
.equ LEAD, 24
.assert T_DAT >= 2, "SDA two ticks after SCL falls at least"
.assert LATE_MS <= 9, "the host's pause must keep the clock extension under 10 ms a byte"
.assert LATE <= 0xFFFF, the poll count must fit 16 bits

.entry CTX, main
.own   PIN_SCL, CTX
.own   PIN_SDA, CTX
.od    PIN_SCL
.od    PIN_SDA

main:
    ADDT  40
    EMIT  SCL | SDA, SCL | SDA, SCL | SDA        ; both let go: the bus idle
    MOVI  r2, 0
next:
    TSTI  r2, 1
    JZ    take                           ; outside a message: wait as long as it takes
    LDLC  LATE
poll:
    RXREADY
    JNZ   take
    DJNZ  poll
    CALL  stop                           ; the host is late: end the message
    GETP  r3
    TSTI  r3, SDA
    JNZ   ended
    LDLC  9                              ; SDA still low: the target sends a 0. A byte it sends
free:                                    ; ends within 9 clocks, and nobody ACKs it
    RDTIME r3
    ADDI  r3, LEAD
    SETT  r3
    EMIT  SCL, 0, SCL
    ADDT  T_LOW
    EMIT  SCL, SCL, SCL
    ADDT  T_SU_STA
    WAITT
    GETP  r3
    TSTI  r3, SDA
    JNZ   freed
    DJNZ  free
freed:
    CALL  startstop                      ; every device starts again
ended:
    MOVI  r2, 0
    MOVI  r0, 0x800
    PUSH  r0
    JMP   next
take:
    POP   r0
    MOV   r3, r0
    SHR   r3, 8
    CMPI  r3, 1
    JZ    start
    TSTI  r2, 1
    JNZ   inside
    CMPI  r3, 7
    JZ    next                           ; STOP outside a message: nothing
    SHL   r0, 24
    SHR   r0, 24
    MOVI  r3, 0x1000
    OR    r0, r3
    PUSH  r0
    JMP   next
inside:
    CMPI  r3, 7
    JNZ   notstop
    CALL  stop
    MOVI  r2, 0
    JMP   next
notstop:
    CMPI  r3, 2
    JZ    write
    CMPI  r3, 5
    JZ    wpec
    CMPI  r3, 6
    JZ    rpec
    MOVI  r0, 0x1FE                      ; a read: 1s (let go), then the ACK bit driven low
    CMPI  r3, 3
    JZ    rd
    MOVI  r0, 0x1FF                      ; NACK: let it go too
    CMPI  r3, 4
    JZ    rd
    MOVI  r0, 0x1000                     ; no such operation: ignored
    PUSH  r0
    JMP   next
rd:
    CALL  xfer                           ; (xfer uses r3: the operation is decided above)
    CALL  pec                            ; the byte read joins the PEC
    PUSH  r0
    JMP   next
rpec:
    MOVI  r0, 0x1FF                      ; the PEC, NACKed
    CALL  xfer
    MOV   r3, r0                         ; against the one worked out
    SHL   r3, 24
    SHR   r3, 24
    CMP   r3, r1
    JZ    rgood
    MOVI  r3, 0x200
    OR    r0, r3
rgood:
    PUSH  r0
    JMP   next

start:
    TSTI  r2, 1
    JNZ   restart
    WAITT                                ; from idle (tBUF kept by the last STOP)
    RDTIME r3
    ADDI  r3, LEAD
    SETT  r3
    EMIT  SDA, 0, SDA                    ; START: SDA falls while SCL is high
    ADDT  T_HD_STA
    EMIT  SCL, 0, SCL
    MOVI  r1, 0                          ; the PEC from the first START
    MOVI  r2, 1
    JMP   write
restart:
    WAITT                                ; SCL low: take the timeline up from now
    RDTIME r3
    ADDI  r3, LEAD
    SETT  r3
    ADDT  T_DAT
    EMIT  SDA, SDA, SDA                  ; SDA let go while SCL is low
    ADDT  T_LOW - T_DAT
    EMIT  SCL, SCL, SCL
    WAITT
    ADDT  TIMEOUT
    WAITP SCL, SCL
    JNZ   tmo
    RDTIME r3
    SETT  r3
    ADDT  T_SU_STA
    EMIT  SDA, 0, SDA                    ; the repeated START
    ADDT  T_HD_STA
    EMIT  SCL, 0, SCL
write:
    SHL   r0, 24                         ; the byte, then the ACK bit let go
    SHR   r0, 23
    ADDI  r0, 1
    CALL  xfer
    CALL  pec
    PUSH  r0
    JMP   next
wpec:
    MOV   r0, r1                         ; the PEC, then the ACK bit let go
    SHL   r0, 1
    ADDI  r0, 1
    CALL  xfer
    PUSH  r0
    JMP   next

xfer:                                    ; 9 clocks of r0[8:0], MSB first; r0 = the line:
    SHL   r0, 23                         ; [7:0] the byte, [8] the ACK bit
    LDSH  r0
    LDLC  9
    WAITT
    RDTIME r3
    ADDI  r3, LEAD
    SETT  r3                             ; SCL fell before now
xbit:
    ADDT  T_DAT
    EMITX SDA, MSB, SDA                  ; 1 lets go
    ADDT  T_LOW - T_DAT
    EMIT  SCL, SCL, SCL
    WAITT
    ADDT  TIMEOUT
    WAITP SCL, SCL                       ; the rise (a target may hold SCL low)
    JNZ   tmo
    RDTIME r3
    SETT  r3
    ADDT  T_SMP
    SAMPLE PIN_SDA, MSB
    ADDT  T_HIGH - T_SMP
    EMIT  SCL, 0, SCL
    DJNZ  xbit
    GETI  r0                             ; [8:1] the byte, [0] the ACK bit
    MOV   r3, r0
    SHR   r0, 1
    TSTI  r3, 1
    JZ    xret
    MOVI  r3, 0x100
    OR    r0, r3
xret:
    RET

pec:                                     ; r1: the PEC after the byte r0[7:0]; uses r3, lc
    MOV   r3, r0
    SHL   r3, 24
    SHR   r3, 24
    XOR   r1, r3
    LDLC  8
pbit:
    SHL   r1, 1
    TSTI  r1, 0x100
    JZ    pnext
    MOVI  r3, 0x107
    XOR   r1, r3
pnext:
    DJNZ  pbit
    RET

stop:                                    ; SCL low: SDA low, SCL up, then SDA up; tBUF
    WAITT
    RDTIME r3
    ADDI  r3, LEAD
    SETT  r3
    ADDT  T_DAT
    EMIT  SDA, 0, SDA
    ADDT  T_LOW - T_DAT
    EMIT  SCL, SCL, SCL
    WAITT
    ADDT  TIMEOUT
    WAITP SCL, SCL
    JNZ   tmo
    RDTIME r3
    SETT  r3
    ADDT  T_SU_STO
    EMIT  SDA, SDA, SDA                  ; STOP
    ADDT  T_BUF
    WAITT
    RET

tmo:                                     ; SCL held low past 25 ms: say so, and end the
    GETI  r0                             ; message once SCL is let go (the bits sampled so far
    MOVI  r0, 0x400                      ; belong to no byte)
    PUSH  r0
twait:
    RDTIME r3
    SETT  r3
    ADDT  TIMEOUT
    WAITP SCL, SCL
    JNZ   twait
    CALL  startstop                      ; every device starts again
    MOVI  r2, 0
    JMP   next

startstop:                               ; SCL high, SDA let go: a START and a STOP; tBUF
    RDTIME r3
    SETT  r3
    ADDT  T_SU_STA
    EMIT  SDA, 0, SDA
    ADDT  T_SU_STO
    EMIT  SDA, SDA, SDA
    ADDT  T_BUF
    WAITT
    RET
