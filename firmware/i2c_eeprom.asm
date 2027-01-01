; I2C EEPROM emulator: a 24C02-compatible target (256 bytes, 8-byte write pages) whose
; memory is the TAPE (one byte per tape word). The chip becomes a real device on a
; real bus - a protocol it was never designed for, in firmware (the tape, D-24).
; Context 0, paired (context 2 stays off), SCL on pin 2, SDA on pin 3, both open-drain
; (value 1 = release).
;
; Supported: byte/page write (S A|W word data.. P), random read (S A|W word Sr A|R ..),
; current-address read (S A|R ..), sequential reads with auto-increment, NACK on a
; foreign address. The address pointer persists across transactions like a 24C02.
; Preload the memory with .tape (or WRITE_TAPE); read it back with READ_TAPE.
;
; Timing, Standard and Fast mode (ticks at 25 MHz, 40 ns; every response is faster in real
; time at a faster clock, and the one minimum, SDA setup, is in ns):
;  * The context is paired: an instruction commits every 2 ticks, and a wait is retried
;    every 4. tmr is kept far in the future (ADDT FAR after every EMIT), so every WAITP
;    is an exact wait: it completes 2 to 5 ticks after the edge.
;  * Each pin change is RDTIME; ADDI LAT; SETT; EMIT: deadline lead exactly 2 ticks
;    (min_lead telemetry reads 2), or the chip refuses the edge (ADMIT/PAST). An answer
;    to an edge (WAITP, JNZ, RDTIME, then LAT) lands <= 18 ticks after it.
;  * The clock is stretched BEFORE an ACK: SCL is held low within 18 ticks of the
;    8th falling edge (Fast-mode tLOW >= 33, which leaves 15 for the pads and the board),
;    so the ACK decision and tape access run while the bus waits. After the ACK clock
;    the controller paces again: SDA is released within 18 ticks of the 9th falling
;    edge, and the next bit is sampled <= 7 ticks after its rising edge, before a
;    repeated START can begin (tSU;STA >= 15). START/STOP polls run every 10 ticks
;    (tHD;STA >= 15).
;  * Each bit the device sends in a read is a stretch too: SCL is held low within 18
;    ticks of the falling edge, the bit goes out 8 ticks later and SCL is released SU
;    after it. A bit driven 18 ticks after the edge with the clock left alone would meet
;    Fast-mode's tVD;DAT, 0.9 us (UM10204 rev. 7.0, Table 11), only from 20 MHz up and
;    with nothing left for the pads; the stretch meets it at any clock.
;  * Every stretch, before an ACK and for each bit of a read, lets SCL go SU = 1,250 ns
;    after SDA is set: Table 11's note [4], tr(max) + tSU;DAT of Standard-mode (1000 +
;    250 ns), which a stretching device owes the bus; it covers Fast-mode's 300 + 100.

.default CTX, 0
.default SCL_PIN, 2
.default SDA_PIN, 3
.default DEV, 0x50
.equ SCL, 1 << SCL_PIN
.equ SDA, 1 << SDA_PIN
.equ BUS, SCL | SDA
.equ LAT, 8                     ; RDTIME..EMIT is 6 ticks (paired): deadline lead 2
.equ FAR, 0xFFFFFF              ; tmr this far ahead turns WAITP into an exact wait
.default CLK_KHZ, 25000
.equ SU_NS, (1250 * CLK_KHZ + 999999) // 1000000 ; SDA set 1,250 ns before SCL is released (32 at 25 MHz)
.equ SU, SU_NS + (7 - SU_NS) * (SU_NS < 7)       ; and at least 7 ticks: the EMIT that releases
                                                ; SCL commits 4 after the one that sets SDA,
                                                ; whose deadline is 2 ahead (3 would do)

.entry CTX, main
.pair CTX                       ; and context CTX ^ 2's slot: a slot every 2 ticks
.own SCL_PIN, CTX
.own SDA_PIN, CTX
.od SCL_PIN
.od SDA_PIN

main:
    ADDT  10                    ; first EMIT commits at tick 5: deadline 10
    EMIT  BUS, BUS, BUS         ; release both lines
    ADDT  FAR
    MOVI  r3, 0                 ; r3 = EEPROM address pointer

; ---- START = SDA falls while SCL stays high: wait for the SDA edge exactly, then look
; at SCL <= 7 ticks after it.
idle:
    WAITP BUS, BUS              ; both high
    JNZ   idle
idle_hi:
    WAITP SDA, 0
    JNZ   idle_rearm            ; tmr window (0.67 s) ran out on an idle bus
    GETP  r1
    TSTI  r1, SCL
    JZ    idle                  ; SCL was low: an ordinary bit, not a START
start:                          ; S or Sr: SCL is still high, the first bit has not begun
    WAITP SCL, 0
    JNZ   start
    CALL  rx_byte               ; address byte; SCL held low after it
    MOV   r2, r0
    SHR   r2, 1
    CMPI  r2, DEV
    JNZ   release               ; not us: no ACK
    TSTI  r0, 1
    JNZ   rd

; ---- write: word address, then data bytes until STOP / Sr
    CALL  ack_rx                ; word address
    MOV   r3, r0
wloop:
    CALL  ack_rx                ; data byte; a STOP / Sr never returns
    STT   r0, r3, 0
    MOV   r1, r3                ; 8-byte page roll-over: r3 = (r3 & ~7) | ((r3 + 1) & 7)
    ADDI  r1, 1
    MOVI  r2, 7
    AND   r1, r2
    STT   r0, r3, 0             ; the same store again: a stop of a pair's driving copy can take
    MOVI  r2, 0xF8              ; one of the two, and the other copy then makes the next
    AND   r3, r2
    OR    r3, r1
    JMP   wloop

; ---- read: bytes from the pointer until the controller NACKs
rd:
    LDT   r0, r3, 0
    SHL   r0, 24
    LDSH  r0                    ; sh = byte, MSB first
    ADDI  r3, 1
    CALL  ack_tx                ; ACK, byte, controller's ACK/NACK -> r2, SCL held
rnext:
    TSTI  r2, SDA
    JNZ   release               ; NACK: done
    LDT   r0, r3, 0
    SHL   r0, 24
    LDSH  r0
    ADDI  r3, 1
    CALL  tx_byte
    JMP   rnext

release:                        ; NACK / foreign address: let go of the bus
    RDTIME r1
    ADDI  r1, LAT
    SETT  r1
    EMIT  BUS, BUS, BUS
    ADDT  FAR
    JMP   idle
idle_rearm:
    RDTIME r1
    SETT  r1
    ADDT  FAR
    JMP   idle_hi

; ---- after a STOP the bus is idle, so the next SDA fall can only be a START (nobody
; may clock without one): no SCL check, which Fast-mode tBUF + tHD;STA leave no time for.
stopped:
    WAITP SDA, 0
    JNZ   stop_rearm
    JMP   start
stop_rearm:
    RDTIME r1
    SETT  r1
    ADDT  FAR
    JMP   stopped

; ---- rx_byte: 8 bits MSB first into r0; returns with SCL held low after bit 8. If SDA
; moves while SCL is high it was a STOP (-> stopped) or a repeated START (-> start):
; the call is abandoned, which is safe with a single link register.
rx_byte:
    MOVI  r0, 0
    LDLC  8
rx_hi:
    WAITP SCL, SCL
    JNZ   rx_hi
    GETP  r1                    ; pins while SCL is high (<= 7 ticks after the edge)
    DJNZ  rx_more
rx_f:                           ; bit 8: stretch as soon as SCL falls
    WAITP SCL, 0
    JNZ   rx_f
    RDTIME r2
    ADDI  r2, LAT
    SETT  r2
    EMIT  SCL, 0, SCL
    ADDT  FAR
    SHL   r0, 1
    TSTI  r1, SDA
    JZ    rx_ret
    ADDI  r0, 1
rx_ret:
    RET
rx_more:                        ; poll for the next event FIRST and shift the bit in
    TSTI  r1, SDA               ; after SCL falls (the low phase has >= 33 ticks): a
    JZ    lo0                   ; repeated START can begin 15 ticks into the high phase.
lo1:                            ; After a 1: SCL falls, or SDA falls = repeated START.
    GETP  r2                    ; 10-tick poll, whatever the other pins do; first look
    TSTI  r2, SCL               ; <= 15 ticks after the edge
    JZ    sh1                   ; SCL fell: next bit
    TSTI  r2, SDA
    JNZ   lo1
    JMP   start                 ; SDA fell with SCL high: repeated START
sh1:
    SHL   r0, 1
    ADDI  r0, 1
    JMP   rx_hi
lo0:                            ; After a 0: SCL falls, or SDA rises = STOP, which
    GETP  r2                    ; reaches `stopped` <= 22 ticks after the edge
    TSTI  r2, SCL               ; (Fast-mode tBUF + tHD;STA leave 52).
    JZ    sh0
    TSTI  r2, SDA
    JZ    lo0
    JMP   stopped               ; SDA rose with SCL high: STOP
sh0:
    SHL   r0, 1
    JMP   rx_hi

; ---- ack_rx: SCL held low on entry. ACK, let the controller clock it, release SDA in
; the following low phase, and receive the next byte (rx_byte returns to our caller).
ack_rx:
    RDTIME r1
    ADDI  r1, LAT
    SETT  r1
    EMIT  SDA, 0, SDA           ; ACK
    ADDT  SU
    EMIT  SCL, SCL, SCL         ; release SCL: the controller clocks the ACK
    WAITT                       ; SCL is ours until then: watch it only after
    ADDT  FAR
    MOVI  r0, 0
    LDLC  8
ar_hi:
    WAITP SCL, SCL
    JNZ   ar_hi
ar_lo:
    WAITP SCL, 0
    JNZ   ar_lo
    RDTIME r1
    ADDI  r1, LAT
    SETT  r1
    EMIT  SDA, SDA, SDA         ; release SDA (<= 18 ticks after the 9th falling edge)
    ADDT  FAR
    JMP   rx_hi

; ---- ack_tx: SCL held low on entry, sh = first byte << 24. ACK, then drive bit 7 in
; the low phase after the ACK clock and send the byte (tx_byte's tail returns).
ack_tx:
    RDTIME r1
    ADDI  r1, LAT
    SETT  r1
    EMIT  SDA, 0, SDA           ; ACK
    ADDT  SU
    EMIT  SCL, SCL, SCL
    WAITT                       ; SCL is ours until then: watch it only after
    ADDT  FAR
    LDLC  7
at_hi:
    WAITP SCL, SCL
    JNZ   at_hi
at_lo:
    WAITP SCL, 0
    JNZ   at_lo
    RDTIME r1
    ADDI  r1, LAT
    SETT  r1
    EMIT  SCL, 0, SCL           ; hold SCL low (a stretch) ...
    ADDT  8
    EMITX SDA, MSB, SDA         ; ... while bit 7 goes out
    ADDT  SU
    EMIT  SCL, SCL, SCL         ; release SCL tSU;DAT after it
    WAITT                       ; SCL is ours until then: watch it only after
    ADDT  FAR
    JMP   tx_bit

; ---- tx_byte: SCL held low on entry (after the previous byte's ACK clock), sh = byte
; << 24. Drives bit 7, releases SCL, sends bits 6..0, releases SDA for the controller's
; ACK/NACK, returns its pins in r2 with SCL held low again.
tx_byte:
    RDTIME r1
    ADDI  r1, LAT
    SETT  r1
    EMITX SDA, MSB, SDA         ; bit 7 (open drain: a 1 releases)
    ADDT  SU
    EMIT  SCL, SCL, SCL
    WAITT                       ; SCL is ours until then: watch it only after
    ADDT  FAR
    LDLC  7
tx_bit:
    WAITP SCL, SCL
    JNZ   tx_bit
tx_lo:
    WAITP SCL, 0
    JNZ   tx_lo
    RDTIME r1
    ADDI  r1, LAT
    SETT  r1
    EMIT  SCL, 0, SCL           ; hold SCL low (a stretch) ...
    ADDT  8
    EMITX SDA, MSB, SDA         ; ... while bits 6..0 go out, one per falling edge
    ADDT  SU
    EMIT  SCL, SCL, SCL         ; release SCL tSU;DAT after it
    WAITT                       ; SCL is ours until then: watch it only after
    ADDT  FAR
    DJNZ  tx_bit
tx_hi2:
    WAITP SCL, SCL
    JNZ   tx_hi2
tx_lo2:
    WAITP SCL, 0
    JNZ   tx_lo2
    RDTIME r1
    ADDI  r1, LAT
    SETT  r1
    EMIT  SDA, SDA, SDA         ; release SDA for the controller's ACK
    ADDT  FAR
tx_hi3:
    WAITP SCL, SCL
    JNZ   tx_hi3
    GETP  r2
tx_lo3:
    WAITP SCL, 0
    JNZ   tx_lo3
    RDTIME r1
    ADDI  r1, LAT
    SETT  r1
    EMIT  SCL, 0, SCL           ; stretch: the next byte is prepared while the bus waits
    ADDT  FAR
    RET
