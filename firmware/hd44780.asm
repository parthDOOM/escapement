; HD44780U character LCD on a 4-bit bus: the chip is the MPU. It initializes the LCD by
; instruction into 4-bit transfers, then carries out the host's instructions, data writes and
; reads, each after the busy flag reads 0. Reference: Hitachi, HD44780U (LCD-II),
; ADE-207-272(Z) Rev. 0.0 (1999): "Interfacing to the MPU" (4 bits on DB4 to DB7, the high
; nibble first; the busy flag read takes two transfers as well), the busy flag (the next
; instruction only once BF is 0), Figure 10 (the address counter is updated tADD = 1.5 clock
; periods after BF turns off: 7.9 us at the slowest oscillator, 190 kHz), Figure 24
; (initializing by instruction, 4-bit: more than 40 ms after VCC rises to 2.7 V, 0011, more
; than 4.1 ms, 0011, more than 100 us, 0011, then 0010; BF cannot be checked before it), and
; the bus timing at VCC 2.7 to 4.5 V, the stricter table (tcycE >= 1000 ns, PWEH >= 450 ns,
; tAS >= 60 ns, tAH >= 20 ns, tDSW >= 195 ns, tH >= 10 ns, tDDR <= 360 ns).
;
; Host (mailbox, context CTX), one word a transfer: [7:0] the byte, [8] RS (0 instruction,
; 1 data), [9] R/W (1 read: [7:0] ignored). A read is answered by one word: the byte read
; (RS 0: the busy flag, which is 0, and the address counter; RS 1: the data). Writes are not
; answered. If the busy flag stays 1 for BUSY_MS, longer than any instruction (or no LCD is
; there and DB7 floats high), the program drops the host's word, read or write, and says 0x100.
; BUSY_MS is the least time: for 20 the program gives up after 27 ms at 25 MHz and 35 at 4 MHz.
; The host's first instruction is the function set with DL = 0 (N and F its own).
;
; Each nibble is a transfer: RS, R/W and DB4 to DB7 set at S (DB let go in a read), E rises at
; S + T_AS (100 ns), the LCD's DB read at S + T_AS + T_DDR (360 ns, and 3 ticks for the input
; synchroniser), E falls at S + T_AS + T_EH (500 ns or more), and the next S is T_EL (600 ns)
; or more later: tcycE 1200 ns at least. Each nibble takes the timeline up from now, which only
; lengthens E's low phase. POWER_MS is the wait before the first transfer: 0 when the host
; starts the program 40 ms or more after the LCD's VCC rose.
;
; Registers: r0 the host's word; r1 the pin image of a nibble (RS, R/W, DB4 to DB7); r2 the
; control image, then the byte read; r3 scratch.

.default CTX, 0
.default CLK_KHZ, 25000
.default PIN_RS, 0
.default PIN_RW, 1
.default PIN_E, 2
.default PIN_D4, 4                       ; DB4 to DB7 on PIN_D4 to PIN_D4 + 3
.default BUSY_MS, 20                     ; the busy flag 1 for longer, at least: given up (an instruction takes 2.2 ms at most)
.default POWER_MS, 0                     ; the wait before initialization
.equ T_AS, (100 * CLK_KHZ + 999999) // 1000000       ; tAS 60 ns
.equ T_DDR, (360 * CLK_KHZ + 999999) // 1000000 + 3  ; tDDR 360 ns, and the synchroniser
.equ T_EH0, (500 * CLK_KHZ + 999999) // 1000000      ; PWEH 450 ns,
.equ T_EH, T_EH0 + (T_DDR + 20 - T_EH0) * (T_EH0 < T_DDR + 20)   ; and room to read DB
.equ T_EL, (600 * CLK_KHZ + 999999) // 1000000       ; E low: tcycE 1000 ns, tAH, tH
.equ T_ADD, (8000 * CLK_KHZ + 999999) // 1000000     ; tADD 7.9 us at 190 kHz
.equ T_INIT1, 4500 * CLK_KHZ // 1000                 ; 4.5 ms (4.1)
.equ T_INIT2, 150 * CLK_KHZ // 1000                  ; 150 us (100)
.equ T_INIT3, 100 * CLK_KHZ // 1000                  ; 100 us: 0011 runs 52.6 us at 190 kHz
.equ T_POWER, POWER_MS * CLK_KHZ + 1
.equ RS, 1 << PIN_RS
.equ RW, 1 << PIN_RW
.equ E, 1 << PIN_E
.equ DB, 0xF << PIN_D4
.equ LEAD, 24
.equ BUSY_N, BUSY_MS * CLK_KHZ // (2 * (LEAD + T_AS + T_EH + T_EL)) + 1   ; reads of BF in that time
.assert BUSY_N <= 0xFFFF, BUSY_MS too long to count
.assert PIN_D4 <= 4, "DB4 to DB7 are four pins in a row: PIN_D4 at most 4"
.assert (RS | RW | E) & DB == 0, RS and R/W and E must be apart from DB4 to DB7
.assert T_POWER < 1 << 24, POWER_MS too long for one wait

.entry CTX, main
.own   PIN_RS, CTX
.own   PIN_RW, CTX
.own   PIN_E, CTX
.own   PIN_D4, CTX
.own   PIN_D4 + 1, CTX
.own   PIN_D4 + 2, CTX
.own   PIN_D4 + 3, CTX

main:
    ADDT  40
    EMIT  RS | RW | E | DB, 0, RS | RW | E | DB      ; every line low, E low
    ADDT  T_POWER
    MOVI  r1, 3 << PIN_D4                ; 0011: function set, 8 bits
    CALL  wnib
    ADDT  T_INIT1
    CALL  wnib
    ADDT  T_INIT2
    CALL  wnib
    ADDT  T_INIT3
    MOVI  r1, 2 << PIN_D4                ; 0010: function set, 4 bits
    CALL  wnib
word:
    POP   r0
    LDLC  BUSY_N
busy:
    MOVI  r2, 0                          ; read BF and the address counter
    MOVI  r1, RW
    CALL  rnib
    CALL  rnib
    TSTI  r2, 0x80
    JZ    ready
    DJNZ  busy                           ; BF 1: read it again
    MOVI  r1, 0x100                      ; for BUSY_MS: give the host's word up
    PUSH  r1
    JMP   word
ready:
    ADDT  T_ADD                          ; tADD: the address counter is updated
    MOVI  r2, 0
    TSTI  r0, 0x100
    JZ    ctl
    MOVI  r2, RS
ctl:
    TSTI  r0, 0x200
    JNZ   read
    MOV   r1, r0                         ; the high nibble
    SHR   r1, 4
    SHL   r1, 28
    SHR   r1, 28 - PIN_D4
    OR    r1, r2
    CALL  wnib
    MOV   r1, r0                         ; the low nibble
    SHL   r1, 28
    SHR   r1, 28 - PIN_D4
    OR    r1, r2
    CALL  wnib
    JMP   word
read:
    MOV   r1, r2
    ADDI  r1, RW
    MOVI  r2, 0
    CALL  rnib
    CALL  rnib
    PUSH  r2
    JMP   word

wnib:                                    ; one write transfer of the image in r1
    WAITT
    RDTIME r3
    ADDI  r3, LEAD
    SETT  r3
    EMITR RS | RW | DB, r1, RS | RW | DB     ; S: RS, R/W 0, DB4 to DB7
    ADDT  T_AS
    EMIT  E, E, E
    ADDT  T_EH
    EMIT  E, 0, E                        ; the LCD takes DB as E falls
    ADDT  T_EL
    RET

rnib:                                    ; one read transfer: r2 = r2 << 4 | DB4 to DB7
    WAITT
    RDTIME r3
    ADDI  r3, LEAD
    SETT  r3
    EMITR RS | RW | DB, r1, RS | RW      ; S: RS, R/W 1, DB let go
    ADDT  T_AS
    EMIT  E, E, E
    ADDT  T_DDR
    WAITT
    GETP  r3                             ; DB from the LCD
    ADDT  T_EH - T_DDR
    EMIT  E, 0, E
    ADDT  T_EL
.if PIN_D4
    SHR   r3, PIN_D4
.endif
    SHL   r3, 28
    SHR   r3, 28
    SHL   r2, 4
    OR    r2, r3
    RET
