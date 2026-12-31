; IO-Link Device (SDCI) through a transceiver: the chip answers a Master on one transmission
; rate, with Direct Parameter page 1, M-sequence TYPE_0 in STARTUP and PREOPERATE and TYPE_2_1
; in OPERATE (8 bits of input Process Data from the host, no output Process Data, no ISDU, no
; Events). Reference: IO-Link Community, IO-Link Interface and System Specification V1.1.4
; (June 2024): 5.3.3.1 (the UART frame: start, 8 data bits LSB first, even parity, one stop
; bit), Table 9 (COM1 4,8, COM2 38,4, COM3 230,4 kbit/s; the eye diagram's r 0,65 and
; s 0,22), Table 10 (the wake-up current pulse TWU 75 to 85 us; TREN at most 500 us), 7.3.2
; (the Master tries COM3, COM2, COM1; a Device supports one), Table 42 (TDSIO 60 to 300 ms),
; 7.3.2.3 (Fallback: SIO after 3 MasterCycleTimes and within TFBD), 7.3.3 (the Device message
; handler: a frame within MaxUARTframeTime, a message with a checksum error or the wrong
; M-sequence type not answered), A.1 (MC, CKT, CKS; the checksum: seed 52h, XOR of all octets
; with the checksum bits 0, compressed 8 to 6 bits by equations A.1), A.2 (TYPE_0, TYPE_2_1),
; A.3 (t1 at most 1 bit time, t2 at most 3, tA 1 to 10), Tables A.7 to A.10, and B.1 (Direct
; Parameter page 1; MasterCommands; reads of other addresses 0, writes ignored).
;
; Pins: RX, the transceiver's receiver (idle high, a start bit low); TX, its transmitter's
; data (idle high); EN, its driver enable (high while the Device sends). The C/Q line's own
; levels are the transceiver's.
;
; Host (mailbox, context CTX): each word is the input Process Data, [7:0]; until the first
; one the Device reports its Process Data invalid. It is looked for once a message, so it
; can go out a cycle later. From the program, one word for each
; MasterCommand: [7:0] the command, [10:8] the state after it (0 SIO, 1 STARTUP,
; 2 PREOPERATE, 3 OPERATE); dropped if the host's mailbox is full.
;
; In SIO the program waits for a wake-up request: RX low for 50 us and high again by 120 us
; (TWU is 75 to 85 us; a COM1 start bit is 208 us), and is then ready at once (TREN). A Master
; message is received frame by frame, each sampled in the middle of its bits from its start
; bit, until no start bit follows within 1.5 bit times of a stop bit (t1 is at most 1): 2
; frames for a read, 3 for a write. A frame that is not a start bit, 8 data bits, even parity
; and a stop bit, a message of the wrong length, checksum or M-sequence type gets no answer;
; the program then waits for 12 quiet bit times. A good message of the wrong M-sequence type in
; PREOPERATE or OPERATE is a Master that has started again: the Device goes back to STARTUP
; (7.3.2.5, Table 45: T11 and T12) and answers the Master's next one. The answer starts TA bit times after the last
; stop bit, its frames LEAD ticks apart (t2), the driver enabled half a bit before it and off
; at its last stop bit's end. SIO again: TDSIO 150 ms after a wake-up request without a valid
; message, or 450 ms after Fallback (3 MasterCycleTimes are 398,4 ms at most; TFBD is 500 ms),
; checked to within 65536 ticks.
;
; Tape (from TAPE): 0 to 15 page 1, 16 to 47 the checksum tables, 48 to 50 the frames
; received, 52 to 54 the frames to send, 56 the state, 57 the Process Data, 58 it is valid,
; 59 the frames to send, 60 the SIO deadline, 61 its kind (0 none, 1 TDSIO, 2 Fallback),
; 62 a MasterCommand to carry out after the answer.

.default CTX, 0
.default CLK_KHZ, 25000
.default COM, 2                          ; the transmission rate: 1, 2 or 3
.default PIN_RX, 0
.default PIN_TX, 1
.default PIN_EN, 2
.default VENDOR_ID, 0x0888
.default DEVICE_ID, 0x0A0B0C
.default TAPE, 0
.equ BAUD, 4800 * (COM == 1) + 38400 * (COM == 2) + 230400 * (COM == 3)
.equ TBIT, (CLK_KHZ * 1000 + BAUD // 2) // BAUD
.equ HALF, TBIT // 2
.equ TA, 8                               ; the answer 8 bit times after the stop bit (1 to 10)
.equ LEAD, 40
; MinCycleTime: TYPE_2_1's M-sequence (5 frames, tA 8, t1 and t2 0) and room: COM1 16,0 ms
; (time base 0,4 ms: 6,4 + 24 * 0,4), COM2 2,3 ms, COM3 0,4 ms
.equ MINCYC, 0x58 * (COM == 1) + 0x17 * (COM == 2) + 0x04 * (COM == 3)
.equ T50US, 50 * CLK_KHZ // 1000
.equ T70US, 70 * CLK_KHZ // 1000
.equ TDSIO, 150 * CLK_KHZ                ; 150 ms
.equ TFB, 450 * CLK_KHZ                  ; 450 ms
.equ P1, TAPE
.equ THI, TAPE + 16
.equ TLO, TAPE + 32
.equ RXB, TAPE + 48
.equ TXB, TAPE + 52
.equ ST, TAPE + 56
.equ PD, TAPE + 57
.equ PDV, TAPE + 58
.equ NTX, TAPE + 59
.equ DL, TAPE + 60
.equ DLON, TAPE + 61
.equ CMD, TAPE + 62
.equ RX, 1 << PIN_RX
.equ TX, 1 << PIN_TX
.equ EN, 1 << PIN_EN
.assert 1 <= COM <= 3, "COM is 1 or 2 or 3"
.assert TAPE <= 193, "the tape region TAPE to TAPE + 62"
.assert (TA - 2) * TBIT >= 1200, "a message checked and its answer built in TA - 2 bit times: COM1 from 4 MHz and COM2 from 7.68 MHz and COM3 from 46.08 MHz"
.assert TBIT * BAUD * 110 <= CLK_KHZ * 1000 * 111, "the bit time within 0.9 percent of the rate: an edge stays inside the eye over 11 bits"
.assert TBIT * BAUD * 110 >= CLK_KHZ * 1000 * 109, "the bit time within 0.9 percent of the rate: an edge stays inside the eye over 11 bits"

.tape P1, 0, 0, MINCYC, 0x00, 0x11, 0x08, 0x00, VENDOR_ID >> 8, VENDOR_ID & 255, DEVICE_ID >> 16, (DEVICE_ID >> 8) & 255, DEVICE_ID & 255, 0, 0, 0, 0
; the checksum's compression (A.1) in two halves: Checksum6 = THI[x >> 4] ^ TLO[x & 15]
.tape THI, 0x00, 0x14, 0x24, 0x30, 0x18, 0x0C, 0x3C, 0x28, 0x28, 0x3C, 0x0C, 0x18, 0x30, 0x24, 0x14, 0x00
.tape TLO, 0x00, 0x11, 0x21, 0x30, 0x12, 0x03, 0x33, 0x22, 0x22, 0x33, 0x03, 0x12, 0x30, 0x21, 0x11, 0x00

.entry CTX, main
.span  CTX                               ; over 256 words: the page of context CTX XOR 2 too
.tape  PD, 0
.tape  PDV, 0                            ; no Process Data from the host yet
.own   PIN_TX, CTX
.own   PIN_EN, CTX

main:
    ADDT  40
    EMIT  TX | EN, TX, TX | EN           ; TX idle high, the driver off
sio:
    MOVI  r0, 0
    STT   r0, r0, ST                     ; SIO
    STT   r0, r0, DLON
sio_wait:                                ; a wake-up request: RX low for 50 us
    ADDT  0x800000
    WAITP RX, 0
    JNZ   sio_wait
    RDTIME r1
    ADDI  r1, T50US
    SETT  r1
    WAITP RX, RX
    JZ    sio_wait                       ; high again before 50 us: not a wake-up request
    ADDT  T70US
    WAITP RX, RX                         ; and high again by 120 us (TWU is 85 us at most)
    JZ    wake
held:                                    ; low longer (a COM1 start bit): not one either
    ADDT  0x800000
    WAITP RX, RX
    JNZ   held
    JMP   sio_wait
wake:
    MOVI  r0, 0
    MOVI  r1, 1
    STT   r1, r0, ST                     ; STARTUP
    STT   r1, r0, DLON                   ; SIO again after TDSIO without a valid message
    RDTIME r1
    MOVI  r2, TDSIO & 0xFFFF
    MOVHI r2, TDSIO >> 16
    ADD   r1, r2
    STT   r1, r0, DL
    STT   r0, r0, CMD

idle:                                    ; communication: wait for a Master message
    RXREADY
    JZ    look                           ; Z = 1: no Process Data from the host
    POP   r1
    MOVI  r0, 0
    STT   r1, r0, PD
    MOVI  r1, 1
    STT   r1, r0, PDV
look:
    MOVI  r0, 0
    LDT   r1, r0, DLON
    TSTI  r1, 3
    JZ    listen
    RDTIME r1                            ; the SIO deadline passed? (the sign of the
    LDT   r2, r0, DL                     ; difference: right across the counter's wrap)
    SUB   r1, r2
    SHR   r1, 31
    JZ    sio
listen:
    RDTIME r1
    ADDI  r1, 0xFFFF
    SETT  r1
    WAITP RX, 0                          ; a start bit
    JNZ   idle

    MOVI  r0, 0
    STT   r0, r0, RXB + 2                ; no third frame yet
    MOVI  r3, 0                          ; frames
frame:
    RDTIME r1
    ADDI  r1, HALF - 4                   ; the start bit's middle (its edge was seen 2 to 7 ticks ago)
    SETT  r1
    LDLC  11
rbit:
    SAMPLE PIN_RX, LSB
    ADDT  TBIT
    DJNZ  rbit
    GETI  r1
    SHR   r1, 21                         ; [0] start, [8:1] data, [9] parity, [10] stop
    STT   r1, r3, RXB
    ADDI  r3, 1
    ADDT  TBIT                           ; to 1.5 bit times after the stop bit
    WAITP RX, 0
    JNZ   ended
    CMPI  r3, 3
    JNZ   frame
    JMP   drop                           ; a fourth frame: not a message of this Device's

ended:                                   ; tmr: 1.5 bit times after the last stop bit
    MOVI  r2, 0
    CALL  check
    MOVI  r2, 1
    CALL  check
    CMPI  r3, 3
    JNZ   checked
    MOVI  r2, 2
    CALL  check
    JMP   checked
check:                                   ; frame r2: start 0, stop 1, even parity; to the octet
    LDT   r1, r2, RXB
    TSTI  r1, 1
    JNZ   drop
    TSTI  r1, 0x400
    JZ    drop
    SHR   r1, 1
    SHL   r1, 23
    SHR   r1, 23                         ; data and parity
    MOV   r0, r1
    SHR   r0, 8
    XOR   r1, r0
    MOV   r0, r1
    SHR   r0, 4
    XOR   r1, r0
    MOV   r0, r1
    SHR   r0, 2
    XOR   r1, r0
    MOV   r0, r1
    SHR   r0, 1
    XOR   r1, r0
    TSTI  r1, 1
    JNZ   drop                           ; odd
    LDT   r1, r2, RXB
    SHR   r1, 1
    SHL   r1, 24
    SHR   r1, 24
    STT   r1, r2, RXB                    ; the octet
    MOVI  r0, 0
    RET
checked:
    MOVI  r0, 0
    LDT   r1, r0, RXB                    ; MC
    MOVI  r2, 3
    TSTI  r1, 0x80
    JZ    count
    MOVI  r2, 2                          ; a read: MC and CKT only
count:
    CMP   r2, r3
    JNZ   drop
    LDT   r2, r0, RXB + 1                ; CKT
    MOV   r1, r2
    SHR   r1, 6
    SHL   r1, 6                          ; its checksum bits 0
    LDT   r3, r0, RXB
    XOR   r1, r3
    LDT   r3, r0, RXB + 2
    XOR   r1, r3
    MOVI  r3, 0x52
    XOR   r1, r3
    CALL  ck6
    SHL   r2, 26
    SHR   r2, 26
    CMP   r1, r2
    JNZ   drop                           ; checksum error
    LDT   r2, r0, RXB + 1
    SHR   r2, 6                          ; the M-sequence type
    LDT   r1, r0, ST
    CMPI  r1, 3
    JZ    operate
    CMPI  r2, 0
    JNZ   restart                        ; STARTUP and PREOPERATE: TYPE_0
    JMP   typed
operate:
    CMPI  r2, 2
    JZ    typed                          ; OPERATE: TYPE_2_1
restart:                                 ; an unexpected type: STARTUP, whatever the state was
    MOVI  r1, 1
    STT   r1, r0, ST
    JMP   drop
typed:
    LDT   r1, r0, DLON
    CMPI  r1, 1
    JNZ   valid
    STT   r0, r0, DLON                   ; a valid message: no TDSIO
valid:
    LDT   r1, r0, RXB                    ; MC
    MOV   r3, r1
    SHL   r3, 27
    SHR   r3, 27                         ; the address
    MOV   r2, r1
    SHL   r2, 25
    SHR   r2, 30                         ; the channel
    TSTI  r1, 0x80
    JNZ   read
    CMPI  r2, 1                          ; a write: only the page channel's
    JNZ   reply0
    LDT   r2, r0, RXB + 2                ; the octet written
    CMPI  r3, 0
    JNZ   param
    STT   r2, r0, CMD                    ; a MasterCommand, carried out after the answer
    JMP   reply0
param:
    CMPI  r3, 1                          ; MasterCycleTime
    JZ    store
    CMPI  r3, 4                          ; RevisionID
    JZ    store
    CMPI  r3, 9                          ; DeviceID 1 to 3
    JC    reply0
    CMPI  r3, 12
    JNC   reply0
store:
    STT   r2, r3, P1
reply0:
    MOVI  r1, 0                          ; no octet read
    MOVI  r2, 0
    JMP   answer
read:
    MOVI  r1, 0
    CMPI  r2, 1
    JNZ   rdone                          ; other channels: 0
    CMPI  r3, 16
    JNC   rdone                          ; page 2: 0
    LDT   r1, r3, P1
rdone:
    MOVI  r2, 1                          ; one octet read
answer:                                  ; r1 the octet read, r2 1 if there is one; r0 = 0
    MOVI  r3, 0
    STT   r3, r0, NTX
    TSTI  r2, 1
    JZ    nood
    STT   r1, r0, TXB
    MOVI  r3, 1
    STT   r3, r0, NTX
nood:
    LDT   r2, r0, ST
    CMPI  r2, 3
    JNZ   nopd
    LDT   r2, r0, PD                     ; OPERATE: the Process Data
    SHL   r2, 24
    SHR   r2, 24
    XOR   r1, r2
    LDT   r3, r0, NTX
    STT   r2, r3, TXB
    ADDI  r3, 1
    STT   r3, r0, NTX
nopd:
    LDT   r2, r0, PDV                    ; PD status: 1 until the host's first word
    MOVI  r3, 0x40
    TSTI  r2, 1
    JZ    status
    MOVI  r3, 0
status:
    XOR   r1, r3
    MOVI  r2, 0x52
    XOR   r1, r2
    CALL  ck6                            ; r1 = Checksum6 of the answer
    OR    r1, r3
    LDT   r3, r0, NTX
    STT   r1, r3, TXB                    ; CKS last
    ADDI  r3, 1
    STT   r3, r0, NTX
    MOVI  r2, 0                          ; the answer's octets (1 to 3) into UART frames
    CALL  uart
    LDT   r3, r0, NTX
    CMPI  r3, 1
    JZ    built
    MOVI  r2, 1
    CALL  uart
    LDT   r3, r0, NTX
    CMPI  r3, 2
    JZ    built
    MOVI  r2, 2
    CALL  uart
built:
    ADDT  (TA - 2) * TBIT                ; half a bit before the answer: the driver on
    EMIT  EN, EN, EN
    ADDT  HALF + (TBIT & 1) - LEAD
    MOVI  r2, 0
send:                                    ; tmr: LEAD before the frame's start bit
    WAITT                                ; (each frame entered alike: t2 is LEAD ticks)
    RDTIME r1
    ADDI  r1, LEAD
    SETT  r1
    LDT   r1, r2, TXB
    LDSH  r1
    LDLC  11
tbit:
    EMITX TX, LSB, TX
    ADDT  TBIT
    DJNZ  tbit
    ADDI  r2, 1
    LDT   r3, r0, NTX
    CMP   r2, r3
    JNZ   send
    EMIT  EN, 0, EN                      ; the last stop bit's end: the driver off
    WAITT                                ; the answer out before listening again
    LDT   r1, r0, CMD                    ; a MasterCommand
    CMPI  r1, 0
    JZ    idle
    STT   r0, r0, CMD
    LDT   r2, r0, ST
    CMPI  r1, 0x5A                       ; Fallback: SIO after TFB
    JNZ   cmd1
    MOVI  r3, 2
    STT   r3, r0, DLON
    RDTIME r3
    MOVI  r2, TFB & 0xFFFF
    MOVHI r2, TFB >> 16
    ADD   r3, r2
    STT   r3, r0, DL
    LDT   r2, r0, ST
    JMP   tell
cmd1:
    CMPI  r1, 0x97                       ; DeviceStartup
    JNZ   cmd2
    MOVI  r2, 1
cmd2:
    CMPI  r1, 0x9A                       ; DevicePreoperate, from STARTUP
    JNZ   cmd3
    CMPI  r2, 1
    JNZ   cmd3
    MOVI  r2, 2
cmd3:
    CMPI  r1, 0x99                       ; DeviceOperate, from STARTUP or PREOPERATE
    JNZ   cmd4
    CMPI  r2, 3
    JZ    cmd4
    MOVI  r2, 3
cmd4:
    STT   r2, r0, ST
tell:
    SHL   r2, 8
    OR    r1, r2
    TXREADY
    JZ    idle                           ; Z = 1: the host's mailbox full, not told
    PUSH  r1
    JMP   idle

drop:                                    ; not answered: wait for 12 quiet bit times
    RDTIME r1
    SETT  r1
    ADDT  12 * TBIT
    WAITP RX, 0
    JZ    drop
    JMP   idle

ck6:                                     ; r1 = Checksum6 of the octet in r1[7:0]; uses r0 = 0
    SHL   r1, 24
    SHR   r1, 24
    MOV   r0, r1
    SHL   r0, 28
    SHR   r0, 28
    LDT   r0, r0, TLO
    SHR   r1, 4
    LDT   r1, r1, THI
    XOR   r1, r0
    MOVI  r0, 0
    RET

uart:                                    ; the octet TXB[r2] to its UART frame: start, data, even parity, stop
    LDT   r1, r2, TXB
    MOV   r3, r1
    SHR   r3, 4
    XOR   r3, r1
    MOV   r0, r3
    SHR   r0, 2
    XOR   r3, r0
    MOV   r0, r3
    SHR   r0, 1
    XOR   r3, r0
    SHL   r3, 31
    SHR   r3, 22                         ; the parity at bit 9
    SHL   r1, 1
    OR    r1, r3
    ADDI  r1, 0x400                      ; the stop bit
    STT   r1, r2, TXB
    MOVI  r0, 0
    RET
