; A full-speed (12 Mb/s) USB keyboard for the bench, at 48 MHz: it types one line, then halts
; (README.md, USB keyboard, Full speed). Not a library program. It halts after REPORT_LIMIT
; acknowledged reports, a tape word the bench sets to the number of reports in the line (default
; 2, one key pressed and released), and it takes one mailbox word per report: a boot report with
; one key has a zero second half, which it stores from r3 (0 on every path into report_take).
; It answers the enumeration requests Windows makes, the LED request, NAKs endpoint 1 while
; the mailbox is empty, and sends each report again when its ACK is lost.
;
; It can have an understudy (docs/32), which adds a tick to every reply, so it replies early:
; - An IN token is recognised by its word alone, which holds PID, address, endpoint and CRC-5,
;   and the word is cleared after each reply, so an old one cannot match. A data packet with a
;   good CRC-16 is acknowledged whatever its toggle (8.6.4), and the PID is read after the SEND.
;   Replies start 21 or 23 ticks after the host's packet, 22 or 24 with an understudy: 6 bit
;   times at most, where USB 2.0 allows 6.5 for a device with a socket (7.1.18.1).
; - A copy that starts again beside a running one goes back to the reports, not to the
;   enumeration, once the computer has read the report descriptor or set the LEDs.
; - REPORT_DATA, REPORTS_ACKED and REPORT_COMMAND are stored twice: when the understudy drives
;   and is stopped in the tick between the lead's store and its own, that store is lost.
; The program spans two pages; a pair runs both copies from the same two (test_usbfs_line.py).
; Checked by test_usbfs_line.py against the USB host model; escert CHECKED.
.own 0, 0
.own 1, 0
.entry 0, main
.pair 0
.span 0
.equ FAR, 0x1ffff
.equ ADDRESS, 0x00
.equ SETUP_TOKEN, 0x01
.equ IN_TOKEN, 0x02
.equ OUT_TOKEN, 0x03
.equ IN_STATUS, 0x04
.equ COMMAND, 0x05
.equ REQUEST, 0x06
.equ PENDING, 0x07
.equ CONFIGURED, 0x08
.equ SETUP_RX, 0x10
.equ DATA_RX, 0x14
.equ IN_RX, 0x18
.equ ACK_RX, 0x1c
.equ OUT_RX, 0x20
.equ TABLE, 0x5c
.equ TOKENS, 0x70
.equ CFG, 0xf0
.tape 0, 0, 0x0010002d, 0x00100069, 0x001000e1, 0x1018003e
.tape CFG, 0x801a6e08, 0x00200002, 0x02270000, 0x00001801, 0x00608005

main:
    MOVI  r3, 0
    MOVI  r4, 0
    MOVI  r1, CFG
    MOVHI r1, 0x3000
    LINE  r1
    GETL  r1
    JMP   return_interrupt        ; to the enumeration, or a copy that joins to the reports

setup_arm:
    RXREADY
    JNZ   report_start
    STT   r3, r3, DATA_RX
    LDT   r0, r3, SETUP_TOKEN
    MOVI  r1, 0x1000 | SETUP_RX
    MOVHI r1, 0x1000
    MOVI  r2, 0x1000 | DATA_RX
    MOVHI r2, 0x1000
    LINE  r1
    ADDT  FAR
    GETL  r1
    LINE  r2
    SHR   r1, 16
    CMPI  r1, 0x1018
    JNZ   setup_arm
    LDT   r1, r3, SETUP_RX
    CMP   r1, r0
    JNZ   setup_arm
    ADDT  256
    WAITT
    LDT   r1, r3, DATA_RX
    SHL   r1, 24
    MOVI  r0, 0
    MOVHI r0, 0xc300
    CMP   r1, r0
    JNZ   setup_arm
    MOVI  r2, 0
    MOVHI r2, 0x00d2
    MOVI  r0, 0x800d
    MOVHI r0, 0x1058
    ADDT  512
    GETL  r1
    CMP   r1, r0
    JNZ   setup_arm
    ADDT  18
    SEND  r2

    LDT   r0, r3, DATA_RX
    SHR   r0, 8
    LDT   r1, r3, DATA_RX + 1
    SHL   r1, 24
    OR    r0, r1
    STT   r0, r3, 0x0f
    MOVI  r1, 0x1000 | IN_RX
    MOVHI r1, 0x1000
    LINE  r1
    TSTI  r0, 0x80
    JNZ   descriptor
    MOV   r1, r0
    SHL   r1, 16
    SHR   r1, 16
    CMPI  r1, 0x0500
    JZ    set_address
    CMPI  r1, 0x0900
    JZ    set_configuration
    CMPI  r1, 0x0921
    JZ    led_out
    CMPI  r1, 0x0a21
    JZ    empty_status
    CMPI  r1, 0x0b21
    JZ    empty_status
    JMP   stall

set_address:
    SHR   r0, 16
    TSTI  r0, 0xff80
    JNZ   stall
    STT   r0, r3, PENDING
    MOVI  r1, 2
    JMP   zero_data

set_configuration:
    SHR   r0, 16
    CMPI  r0, 2
    JNC   stall
    STT   r0, r3, PENDING
    MOVI  r1, 3
    JMP   zero_data

empty_status:
    MOVI  r1, 1
zero_data:
    MOVI  r2, 0x8000
    MOVHI r2, 0x004b
    JMP   queue_in

descriptor:
    ; Eight request keys have distinct indices under this hash.
    MOV   r2, r0
    SHR   r2, 1
    XOR   r2, r0
    MOV   r1, r0
    SHR   r1, 17
    XOR   r2, r1
    MOV   r1, r0
    SHR   r1, 23
    XOR   r2, r1
    MOVI  r1, 7
    AND   r2, r1
    SHL   r2, 1
    ADDI  r2, TABLE
    LDT   r1, r2, 0
    CMP   r1, r0
    JNZ   stall
found:
    LDT   r0, r2, 1
    LDT   r1, r3, DATA_RX + 1
    SHR   r1, 24
    LDT   r2, r3, DATA_RX + 2
    SHL   r2, 24
    SHR   r2, 16
    OR    r1, r2
    MOV   r2, r0
    SHR   r2, 8
    CMP   r2, r1
    JNC   truncate
    MOV   r1, r2
truncate:
    MOVI  r2, 0xff
    AND   r0, r2
    MOV   r2, r1
    SHR   r2, 4
    SHL   r2, 24
    SHL   r1, 28
    SHR   r1, 17
    OR    r2, r1
    OR    r2, r0
    MOVI  r0, 0x8000
    MOVHI r0, 0x004b
    OR    r2, r0
    MOVI  r1, 0
    JMP   queue_in

stall:
    MOVI  r1, 4
    MOVI  r2, 0
    MOVHI r2, 0x001e
queue_in:
    STT   r1, r3, REQUEST
    LDT   r0, r3, IN_TOKEN
    LDT   r3, r3, IN_STATUS
    JMP   first_in
in_arm:
    MOVI  r1, 0x1000 | IN_RX
    MOVHI r1, 0x1000
    LINE  r1
first_in:
    RDTIME r1
    TSTI r1, 2
    JZ in_wait_phase
    NOP
in_wait_phase:
    ADDT  FAR
    GETL  r1
    LDT   r1, r0, (IN_RX - 0x69) & 0xff
    CMP   r1, r0                  ; the whole token: PID, address, endpoint, CRC-5
    JNZ   in_arm
    ADDT  20
    SEND  r2
    STT   r4, r0, (IN_RX - 0x69) & 0xff     ; so that only a new token can match
    STT   r4, r0, (IN_RX - 0x69) & 0xff
    MOVI  r3, 0
    LDT   r2, r3, REQUEST
    CMPI  r2, 4
    JZ    return_interrupt
    MOVI  r0, 0x1000 | OUT_RX
    MOVHI r0, 0x1000
    MOVI  r2, 0x1000 | ACK_RX
    MOVHI r2, 0x1000
    LINE  r2
    ADDT  3000
    GETL  r1
    LINE  r0
    SHR   r1, 16
    CMPI  r1, 0x1008
    JNZ   setup_arm
    LDT   r1, r3, ACK_RX
    CMPI  r1, 0xd2
    JNZ   setup_arm
    LDT   r1, r3, REQUEST
    CMPI  r1, 0
    JZ    expect_out
    CMPI  r1, 2
    JZ    change_address
    CMPI  r1, 5
    JZ    led_done
    CMPI  r1, 3
    JNZ   return_interrupt
    LDT   r1, r3, PENDING
    STT   r1, r3, CONFIGURED
    CMPI  r1, 1
    JZ    return_interrupt
    STT   r3, r3, 0x05
    JMP   setup_arm

change_address:
    LDT   r0, r3, PENDING
    STT   r0, r3, ADDRESS
    LDT   r0, r0, TOKENS
    MOV   r1, r0
    MOVHI r1, 0x1018
    STT   r1, r3, IN_STATUS
    SHR   r0, 16
    SHL   r0, 8
    ADDI  r0, 0x69
    STT   r0, r3, IN_TOKEN
    MOVI  r1, 0x44
    XOR   r1, r0
    STT   r1, r3, SETUP_TOKEN
    MOVI  r1, 0x88
    XOR   r1, r0
    STT   r1, r3, OUT_TOKEN
    JMP   setup_arm

expect_out:
    MOVI  r2, 0x1000 | OUT_RX
    MOVHI r2, 0x1000
    LDT   r0, r3, OUT_TOKEN
wait_out:
    ADDT  FAR
    GETL  r1
    LINE  r2
    SHR   r1, 16
    CMPI  r1, 0x1018
    JNZ   wait_out
    LDT   r1, r3, OUT_RX
    CMP   r1, r0
    JNZ   wait_out
    MOVI  r0, 0x800d
    MOVHI r0, 0x1018
    MOVI  r2, 0
    MOVHI r2, 0x00d2
    RDTIME r1
    TSTI r1, 2
    JZ out_wait_phase
    NOP
out_wait_phase:
    ADDT  900
    GETL  r1
    CMP   r1, r0
    JNZ   setup_arm
    ADDT  20
    SEND  r2
    LDT   r1, r3, OUT_RX
    CMPI  r1, 0x4b
    JNZ   setup_arm
    LDT   r0, r3, 0x0f
    MOVI  r1, 0x0681
    MOVHI r1, 0x2200
    CMP   r0, r1
    JNZ   return_interrupt
    LDT   r1, r3, CONFIGURED
    CMPI  r1, 1
    JZ    led_done
    JMP   setup_arm
.tapeb 0x24, 0x12, 0x1, 0x10, 0x1, 0x0, 0x0, 0x0, 0x40, 0x9, 0x12, 0x1, 0x0, 0x4, 0x1, 0x0, 0x2, 0x0, 0x1
.tapeb 0x29, 0x9, 0x2, 0x22, 0x0, 0x1, 0x1, 0x0, 0x80, 0x32, 0x9, 0x4, 0x0, 0x0, 0x1, 0x3, 0x1, 0x1, 0x0, 0x9, 0x21, 0x11, 0x1, 0x0, 0x1, 0x22, 0x3f, 0x0, 0x7, 0x5, 0x81, 0x3, 0x8, 0x0, 0xa
.tapeb 0x32, 0x4, 0x3, 0x9, 0x4
.tapeb 0x33, 0x16, 0x3, 0x45, 0x0, 0x73, 0x0, 0x63, 0x0, 0x61, 0x0, 0x70, 0x0, 0x65, 0x0, 0x6d, 0x0, 0x65, 0x0, 0x6e, 0x0, 0x74, 0x0
.tapeb 0x39, 0x5, 0x1, 0x9, 0x6, 0xa1, 0x1, 0x5, 0x7, 0x19, 0xe0, 0x29, 0xe7, 0x15, 0x0, 0x25, 0x1, 0x75, 0x1, 0x95, 0x8, 0x81, 0x2, 0x95, 0x1, 0x75, 0x8, 0x81, 0x1, 0x95, 0x5, 0x75, 0x1, 0x5, 0x8, 0x19, 0x1, 0x29, 0x5, 0x91, 0x2, 0x95, 0x1, 0x75, 0x3, 0x91, 0x1, 0x95, 0x6, 0x75, 0x8, 0x15, 0x0, 0x25, 0x65, 0x5, 0x7, 0x19, 0x0, 0x29, 0x65, 0x81, 0x0, 0xc0
.tapeb 0x49, 0x0, 0x0
.tapeb 0x4a, 0x0, 0x0
.tapeb 0x4b, 0x0, 0x0
.tape TABLE, 0x80, 0x249, 0x81, 0x24a, 0x1000680, 0x1224, 0x82, 0x24b, 0x2000680, 0x2229, 0x22000681, 0x3f39, 0x3000680, 0x432, 0x3020680, 0x1633
.tape TOKENS, 0x1000003e, 0xe8010076, 0xa8028076, 0x5003803e, 0x2804c076, 0xd005c03e, 0x9006403e, 0x68074076, 0x6008601a, 0x98096052, 0xd80ae052, 0x200be01a, 0x580ca052, 0xa00da01a, 0xe00e201a, 0x180f2052, 0xf010302c, 0x8113064, 0x4812b064, 0xb013b02c, 0xc814f064, 0x3015f02c, 0x7016702c, 0x88177064, 0x80185008, 0x78195040, 0x381ad040, 0xc01bd008, 0xb81c9040, 0x401d9008, 0x1e1008, 0xf81f1040, 0x9820985b, 0x60219813, 0x20221813, 0xd823185b, 0xa0245813, 0x5825585b, 0x1826d85b, 0xe027d813, 0xe828f87f, 0x1029f837, 0x502a7837, 0xa82b787f, 0xd02c3837, 0x282d387f, 0x682eb87f, 0x902fb837, 0x7830a849, 0x8031a801, 0xc0322801, 0x38332849, 0x40346801, 0xb8356849, 0xf836e849, 0x37e801, 0x838c86d, 0xf039c825, 0xb03a4825, 0x483b486d, 0x303c0825, 0xc83d086d, 0x883e886d, 0x703f8825, 0x48400c62, 0xb0410c2a, 0xf0428c2a, 0x8438c62, 0x7044cc2a, 0x8845cc62, 0xc8464c62, 0x30474c2a, 0x38486c46, 0xc0496c0e, 0x804aec0e, 0x784bec46, 0x4cac0e, 0xf84dac46, 0xb84e2c46, 0x404f2c0e, 0xa8503c70, 0x50513c38, 0x1052bc38, 0xe853bc70, 0x9054fc38, 0x6855fc70, 0x28567c70, 0xd0577c38, 0xd8585c54, 0x20595c1c, 0x605adc1c, 0x985bdc54, 0xe05c9c1c, 0x185d9c54, 0x585e1c54, 0xa05f1c1c, 0xc0609407, 0x3861944f, 0x7862144f, 0x80631407, 0xf864544f, 0x655407, 0x4066d407, 0xb867d44f, 0xb068f423, 0x4869f46b, 0x86a746b, 0xf06b7423, 0x886c346b, 0x706d3423, 0x306eb423, 0xc86fb46b, 0x2070a415, 0xd871a45d, 0x9872245d, 0x60732415, 0x1874645d, 0xe0756415, 0xa076e415, 0x5877e45d, 0x5078c431, 0xa879c479, 0xe87a4479, 0x107b4431, 0x687c0479, 0x907d0431, 0xd07e8431, 0x287f8479

led_done:
    MOVI  r1, 1
    STT   r1, r3, 0x05
    JMP   report_start

led_out:
    MOVI  r1, 0x0921
    MOVHI r1, 0x0200
    CMP   r1, r0
    JNZ   stall
    LDT   r1, r3, DATA_RX + 1
    MOVI  r0, 0
    MOVHI r0, 0x0100
    ADDI  r0, 2
    CMP   r1, r0
    JNZ   stall
    LDT   r1, r3, DATA_RX + 2
    TSTI  r1, 0xff
    JNZ   stall

    MOVI  r2, 0x1000 | IN_RX
    MOVHI r2, 0x1000
    LDT   r0, r3, OUT_TOKEN
led_wait:
    ADDT  FAR
    GETL  r1
    LINE  r2
    SHR   r1, 16
    CMPI  r1, 0x1018
    JNZ   led_wait
    LDT   r1, r3, IN_RX
    CMP   r1, r0
    JNZ   led_wait

    MOVI  r0, 0x800d
    MOVHI r0, 0x1020
    MOVI  r2, 0
    MOVHI r2, 0x00d2
    MOVI  r3, 0xff
    RDTIME r1
    TSTI  r1, 2
    JZ    led_aligned
    NOP
led_aligned:
    ADDT  900
    GETL  r1
    CMP   r1, r0
    JNZ   led_retry
    ADDT  20
    SEND  r2
    LDT   r1, r3, (IN_RX - 0xff) & 0xff
    AND   r1, r3
    CMPI  r1, 0x4b
    JNZ   led_retry
    MOVI  r3, 0
    MOVI  r1, 0x1000 | IN_RX
    MOVHI r1, 0x1000
    LINE  r1
    MOVI  r1, 5
    JMP   zero_data
led_retry:
    MOVI  r3, 0
    JMP   setup_arm

.equ EP1_TOKEN_XOR, 11567104
.equ EP1_STATUS_XOR, 1582
.equ REPORT_TOKEN, 0x09
.equ REPORT_STATUS, 0x0a
.equ REPORT_COMMAND, 0x0b
.equ REPORTS_ACKED, 0x0c
.equ REPORT_DATA, 0x0d
.equ REPORT_LIMIT, 0x50
.tape REPORT_LIMIT, 2

report_start:
    STT   r3, r3, 0x12
    STT   r3, r3, 0x11
    ; Endpoint 1 differs from endpoint 0 by a fixed CRC5 and CRC16 delta.
    LDT   r0, r3, IN_TOKEN
    MOVI  r1, EP1_TOKEN_XOR & 0xffff
    MOVHI r1, EP1_TOKEN_XOR >> 16
    XOR   r0, r1
    STT   r0, r3, REPORT_TOKEN
    LDT   r0, r3, IN_STATUS
    MOVI  r1, EP1_STATUS_XOR
    XOR   r0, r1
    STT   r0, r3, REPORT_STATUS

    MOVI  r2, 0xc000 | REPORT_DATA
    MOVHI r2, 0x00c3
    LDT   r1, r3, REPORTS_ACKED
    TSTI  r1, 1
    JZ    report_start_command
    MOVHI r2, 0x004b
report_start_command:
    STT   r2, r3, REPORT_COMMAND
    MOVI  r1, 0x1000 | IN_RX
    MOVHI r1, 0x1000
    LINE  r1

report_idle:
    RXREADY
    JNZ   report_take
    MOVI  r2, 0
    MOVHI r2, 0x005a
    JMP   report_load_token

report_take:
    POP   r1
    STT   r1, r3, REPORT_DATA
    STT   r1, r3, REPORT_DATA
    STT   r3, r3, REPORT_DATA + 1

report_load:
    LDT   r2, r3, REPORT_COMMAND
report_load_token:
    LDT   r0, r3, REPORT_TOKEN
    LDT   r3, r3, REPORT_STATUS
    JMP   report_phase_wait

report_arm:
    MOVI  r1, 0x1000 | IN_RX
    MOVHI r1, 0x1000
    LINE  r1
    LDT   r1, r0, (IN_RX - 0x69) & 0xff
    SHL   r1, 24
    SHR   r1, 24
    CMPI  r1, 0x2d
    JZ    report_control
    TSTI  r2, 0x8000
    JNZ   report_phase_wait
    RXREADY
    JZ    report_phase_wait
    MOVI  r3, 0
    JMP   report_take
report_phase_wait:
    RDTIME r1
    TSTI  r1, 2
    JZ    report_wait
    NOP
report_wait:
    ADDT  FAR
    GETL  r1
    LDT   r1, r0, (IN_RX - 0x69) & 0xff
    CMP   r1, r0                  ; the whole token: PID, address, endpoint, CRC-5
    JNZ   report_arm
    ADDT  20
    SEND  r2
    STT   r4, r0, (IN_RX - 0x69) & 0xff     ; so that only a new token can match
    STT   r4, r0, (IN_RX - 0x69) & 0xff

    MOVI  r3, 0
    TSTI  r2, 0x8000
    JZ    report_nak_sent
    STT   r2, r3, 0x12
    MOVI  r0, 0x1000 | IN_RX
    MOVHI r0, 0x1000
    MOVI  r2, 0x1000 | ACK_RX
    MOVHI r2, 0x1000
    LINE  r2
    ADDT  650
    GETL  r1
    LINE  r0
    SHR   r1, 16
    CMPI  r1, 0x1008
    JNZ   report_load
    LDT   r1, r3, ACK_RX
    CMPI  r1, 0xd2
    JNZ   report_load
    LDT   r1, r3, REPORTS_ACKED
    ADDI  r1, 1
    STT   r1, r3, REPORTS_ACKED
    STT   r1, r3, REPORTS_ACKED
    LDT   r0, r3, REPORT_LIMIT
    CMP   r1, r0
    JZ    report_done
    LDT   r2, r3, REPORT_COMMAND
    MOVI  r1, 0
    MOVHI r1, 0x0088
    XOR   r2, r1
    STT   r2, r3, REPORT_COMMAND
    STT   r2, r3, REPORT_COMMAND
    JMP   report_idle
report_nak_sent:
    MOVI  r1, 0x1000 | IN_RX
    MOVHI r1, 0x1000
    LINE  r1
    JMP   report_idle
report_done:
    HALT

report_control:
    MOVI  r3, 0
    JMP   setup_arm

return_interrupt:
    LDT   r1, r3, 0x05
    CMPI  r1, 1
    JZ    report_start
    JMP   setup_arm
