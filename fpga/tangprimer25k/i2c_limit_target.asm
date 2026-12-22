; 50 MHz Fast-mode bench target for one write-register-data / repeated-START /
; read-one transaction at 0x42. It returns A5 and reports the received register
; and data to the host through mailbox 1. Paired context 1 leaves context 3 off.
; It samples uio[2:3] and drives uio[6:7] open-drain through the two jumpers.
; UM10204 Rev. 7 Table 11: 900 ns for an unstretched ACK or data bit. A stretched
; bit must be set up before the target releases SCL. DELAY and RELEASE are
; measured from RDTIME after seeing SCL fall. Check the actual edges on the bus.
.default DELAY, 36
.default RELEASE, 0   ; zero: no stretch. Otherwise SDA is set up before release.
.default RISE_ADVANCE, 0    ; lead an open-drain release to allow for the board's rise time
.default ADDRESS_RELEASE, 0 ; optional release deadline from the second address fall observation
.equ END, RELEASE + (RELEASE == 0) * (DELAY + 2)
.assert (RISE_ADVANCE >= 0) & (DELAY - RISE_ADVANCE >= 15), leave time to schedule SDA
.assert END >= 21, leave time to schedule SCL release
.assert (RELEASE == 0) | (RELEASE - DELAY >= 20), allow Fast-mode rise and data setup before releasing SCL
.assert (ADDRESS_RELEASE == 0) | ((ADDRESS_RELEASE >= 22) & (RELEASE == 0)), address hold uses a separate clock
.equ FAR, 0x7FFFFF
.equ SCL, 1 << 2
.equ SDA, 1 << 3
.equ BUS, SCL | SDA
.equ STRETCH, 1 << 6
.equ DATA, 1 << 7
.equ OUT, STRETCH | DATA
.equ CLOCK, STRETCH * (RELEASE == 0)
.equ ADDR, 0x42 << 1

.pair 1
.entry 1, main
.own 6, 1
.own 7, 1
.od 6
.od 7

main:
    ADDT  20
    EMIT  OUT, OUT, OUT
    ADDT  FAR
    WAITP BUS, SCL                 ; START
    JNZ   finish
.if ADDRESS_RELEASE
    CALL  receive_with_address_hold
.else
    CALL  receive
.endif
    CMPI  r3, ADDR
    JNZ   finish
    MOVI  r0, 0
    CALL  drive
    CALL  release_data
    CALL  receive
    MOV   r2, r3                   ; keep the register address through the data byte
    CALL  drive
    CALL  release_data
    CALL  receive
    SHL   r2, 8
    OR    r2, r3
    CALL  drive
    CALL  release_data
    PUSH  r2
    WAITP BUS, SCL                 ; repeated START
    JNZ   finish
    CALL  receive
    CMPI  r3, ADDR | 1
    JNZ   finish
    CALL  drive
    CALL  release_data
    MOVI  r2, 0xA5
    LDLC  8
send:
    MOVI  r0, 0
    TSTI  r2, 0x80
    JZ    send_bit
    MOVI  r0, DATA
send_bit:
    CALL  drive
    SHL   r2, 1
    DJNZ  send
    CALL  release_data
    WAITP BUS, BUS                 ; the controller's NACK
    JNZ   finish
    MOVI  r2, 1
    PUSH  r2
finish:
    RDTIME r1
    ADDI  r1, 8
    SETT  r1
    EMIT  OUT, OUT, OUT
    HALT

receive:
    MOVI  r3, 0
    LDLC  8
receive_bit:
    WAITP SCL, 0
    JNZ   finish
receive_rise:
    WAITP SCL, SCL
    JNZ   finish
    GETP  r1
    SHL   r3, 1
    TSTI  r1, SDA
    JZ    receive_next
    ADDI  r3, 1
receive_next:
    DJNZ  receive_bit
    RET

release_data:
    WAITP SCL, 0
    JNZ   finish
    RDTIME r1
    ADDI  r1, 8
    SETT  r1
    EMIT  DATA, DATA, DATA
    ADDT  FAR
    RET

drive:
    WAITP SCL, 0
    JNZ   finish
    RDTIME r1
    ADDI  r1, 8
    SETT  r1
.if ADDRESS_RELEASE == 0
    EMIT  STRETCH, CLOCK, STRETCH
.endif
    TSTI  r0, DATA
    JZ    pull_sda_low
    ADDT  DELAY - RISE_ADVANCE - 8
    EMITR DATA, r0, DATA
    ADDT  END - DELAY + RISE_ADVANCE
    JMP   release_clock
pull_sda_low:
    ADDT  DELAY - 8
    EMITR DATA, r0, DATA
    ADDT  END - DELAY
release_clock:
    EMIT  STRETCH, STRETCH, STRETCH
    WAITT
    ADDT  FAR
    WAITP SCL, SCL
    JNZ   finish
    RET

.if ADDRESS_RELEASE
; The normal receive loop handles clocks 2–8. Hold only clock 2, with SDA
; still owned by the controller. Re-arm the target wait after scheduling SCL.
receive_with_address_hold:
    WAITP SCL, 0
    JNZ   finish
    WAITP SCL, SCL
    JNZ   finish
    GETP  r3
    SHL   r3, 28                  ; keep just the first SDA bit
    SHR   r3, 31
    LDLC  7
    WAITP SCL, 0
    JNZ   finish
    RDTIME r1
    ADDI  r1, 8
    SETT  r1
    EMIT  STRETCH, 0, STRETCH
    ADDT  ADDRESS_RELEASE - 8
    EMIT  STRETCH, STRETCH, STRETCH
    WAITT
    ADDT  FAR
    JMP   receive_rise
.endif
