; PROFIBUS DP master, the data link (FDL) side: the chip sends the host's requests on an
; RS-485 line and returns the stations' responses; the host composes the DP services on top
; (Diagnosis SAP 60, Set_Prm 61, Chk_Cfg 62, Data_Exchange). The PROFIBUS standard (IEC 61158,
; EN 50170) is not public. References: the open-source DP master profirust (github.com/rahix/
; profirust, main branch, December 2026): src/consts.rs (SD1 10h, SD2 68h, SD3 A2h, SC E5h,
; ED 16h; the DP SAPs), src/fdl/telegram.rs (SD1 for 3 octets DA SA FC, SD3 for 11, SD2
; otherwise with LE and LEr equal and SD2 again; the FCS the sum of DA to the last data octet
; modulo 256; bit 7 of DA and SA announces a DSAP and an SSAP; a request's FC 40h | FCB FCV |
; type, the SDN types 0, 4 and 6 expecting no reply), src/fdl/parameters.rs (the slot time in
; bits: 100 up to 187.5 kbit/s, 200 at 500 kbit/s; min TSDR 11 bits; the retry limit, 1 by
; default), src/fdl/active.rs ("Wait for 33 bit times since last bus activity. This
; synchronization pause is required before every transmission."; the slot time counted from the
; last bus activity), src/phy/serial.rs (8 data bits, even parity, 1 stop bit); and Siemens,
; SIMATIC NET FDL Programming Interface (the bus parameters' names and meanings).
;
; Pins: RX, the RS-485 receiver (idle high, a start bit low); TX, the transmitter's data (idle
; high); DE, its driver enable (high while the master sends).
;
; Host (mailbox, context CTX), a request an octet a word: DA, SA, FC, then DSAP and SSAP if DA
; and SA say so, then the data; [7:0] the octet, [8] 1 on the last; 3 to 60 octets. Each is
; answered by a status word: [7:0] the response's octets (DA to the last data octet; 0 for SC
; or none), [8] the response was SC (E5h), [9] no valid response after the retries, [10] no
; response expected (SDN), [15:12] the transmissions; then the response's octets, four to a
; word, the first in [31:24]. 1000h: a request of under 3 or over 60 octets, not sent.
;
; Before each transmission the line must have been idle 33 bit times (TSYN), counted again from
; any low. The telegram's characters go back to back, the driver on from a bit before the
; first start bit to the last stop bit's end. The response's first start bit is awaited until
; SLOT_BITS after the request's end; each character is sampled 0.4 of the way into its bits from
; its own start bit, and the response ends when no start bit follows within 1.4 bit times. A
; response that is not SC, or SD1, SD2 or SD3 with LE equal to LEr, even parity and stop bits,
; the right length, FCS and ED 16h, or none at all, is retried MAX_RETRY times, each after TSYN.
;
; Tape (from TAPE): 0 to 65 the request as UART frames (SD2's header in 0 to 3, the octets from
; 4, then FCS and ED); 66 to 131 the response's characters; 132 one past the last frame, 133 the
; first frame, 134 a reply expected, 135 transmissions, 136 retries made, 137 the response's
; first octet's place and 138 its octets.

.default CTX, 0
.default CLK_KHZ, 25000
.default BAUD, 500000                    ; 9600 to 500000 bit/s
.default SLOT_BITS, 200                  ; the slot time (TSL), bit times
.default MAX_RETRY, 1                    ; retries after no valid response, 1 to 14
.default PIN_RX, 0
.default PIN_TX, 1
.default PIN_DE, 2
.default TAPE, 0
.equ TBIT, (CLK_KHZ * 1000 + BAUD // 2) // BAUD
.equ HALF, TBIT // 2
.equ S04, 2 * TBIT // 5                  ; 0.4 of a bit
.equ SLOT, SLOT_BITS * TBIT
.equ MAXO, 60
.equ TXB, TAPE
.equ RXB, TAPE + 66
.equ S_END, TAPE + 132
.equ S_FIRST, TAPE + 133
.equ S_REPLY, TAPE + 134
.equ S_TX, TAPE + 135
.equ S_RETRY, TAPE + 136
.equ S_P, TAPE + 137
.equ S_M, TAPE + 138
.equ RX, 1 << PIN_RX
.equ TX, 1 << PIN_TX
.equ DE, 1 << PIN_DE
.equ LEAD, 40
.assert TAPE <= 117, "the tape region TAPE to TAPE + 138"
.assert TBIT * BAUD * 200 <= CLK_KHZ * 1000 * 201, "the bit time within 0.5 percent of the rate"
.assert TBIT * BAUD * 200 >= CLK_KHZ * 1000 * 199, "the bit time within 0.5 percent of the rate"
.assert TBIT >= 48, "a start bit caught right after the last stop bit: 48 ticks a bit at least"
.assert 1 <= MAX_RETRY <= 14, "MAX_RETRY 1 to 14 (the status word counts 15 transmissions at most)"

.entry CTX, main
.span  CTX                               ; over 256 words: the page of context CTX XOR 2 as well
.own   PIN_TX, CTX
.own   PIN_DE, CTX

main:
    ADDT  40
    EMIT  TX | DE, TX, TX | DE           ; TX idle high, the driver off
request:
    MOVI  r3, 0                          ; octets
    MOVI  r2, 0                          ; their sum: the FCS
take:
    POP   r0
    MOV   r1, r0
    SHL   r1, 24
    SHR   r1, 24
    ADD   r2, r1
    CMPI  r3, MAXO
    JNC   skip                           ; past 60: kept out, refused below
    STT   r1, r3, TXB + 4
skip:
    ADDI  r3, 1
    TSTI  r0, 0x100
    JZ    take
    CMPI  r3, 3
    JC    refuse
    CMPI  r3, MAXO + 1
    JC    accept
refuse:
    MOVI  r0, 0x1000
    PUSH  r0
    JMP   request
accept:
    MOVI  r0, 0                          ; a reply expected unless SDN (types 0, 4, 6)
    LDT   r1, r0, TXB + 6                ; FC
    SHL   r1, 28
    SHR   r1, 28
    MOVI  r0, 1
    CMPI  r1, 0
    JZ    sdn
    CMPI  r1, 4
    JZ    sdn
    CMPI  r1, 6
    JNZ   expect
sdn:
    MOVI  r0, 0
expect:
    MOVI  r1, 0
    STT   r0, r1, S_REPLY
    STT   r2, r3, TXB + 4                ; the FCS after the octets
    MOVI  r2, 0x16
    STT   r2, r3, TXB + 5                ; then ED
    MOV   r2, r3
    ADDI  r2, 6
    STT   r2, r1, S_END
    MOVI  r0, 3                          ; the first frame: SD1 or SD3 at 3,
    MOVI  r2, 0x10
    CMPI  r3, 3
    JZ    short
    MOVI  r2, 0xA2
    CMPI  r3, 11
    JZ    short
    MOVI  r2, 0x68                       ; or SD2 LE LEr SD2 from 0
    STT   r2, r1, TXB
    STT   r3, r1, TXB + 1
    STT   r3, r1, TXB + 2
    MOVI  r0, 0
short:
    STT   r2, r1, TXB + 3
    STT   r0, r1, S_FIRST
    MOV   r2, r0
frames:                                  ; the octets into UART frames, in place
    LDT   r1, r2, TXB
    CALL  uart
    STT   r1, r2, TXB
    ADDI  r2, 1
    MOVI  r0, 0
    LDT   r3, r0, S_END
    CMP   r2, r3
    JNZ   frames
    STT   r0, r0, S_TX
    STT   r0, r0, S_RETRY

send:
    MOVI  r0, 0
    LDT   r1, r0, S_TX
    ADDI  r1, 1
    STT   r1, r0, S_TX
idle:                                    ; TSYN: 33 bit times with no low on the line
    MOVI  r2, 0
    RDTIME r0
    SETT  r0
quiet:
    ADDT  TBIT
    WAITP RX, 0
    JZ    idle
    ADDI  r2, 1
    CMPI  r2, 33
    JNZ   quiet
    RDTIME r1
    ADDI  r1, LEAD
    SETT  r1
    EMIT  DE, DE, DE                     ; the driver on, a bit ahead
    ADDT  TBIT - LEAD                    ; tmr: LEAD before the first start bit
    MOVI  r0, 0
    LDT   r2, r0, S_FIRST
txchar:                                  ; (every character entered alike)
    WAITT
    LDT   r1, r2, TXB
    LDSH  r1
    LDLC  11
txbit:
    ADDT  LEAD
    EMITX TX, LSB, TX
    ADDT  TBIT - LEAD
    DJNZ  txbit
    ADDI  r2, 1
    LDT   r3, r0, S_END
    CMP   r2, r3
    JNZ   txchar
    ADDT  LEAD                           ; the last stop bit's end
    EMIT  DE, 0, DE
    WAITT
    LDT   r1, r0, S_REPLY
    TSTI  r1, 1
    JZ    noreply
    RDTIME r1                            ; the slot, from the request's end
    MOVI  r2, SLOT & 0xFFFF
    MOVHI r2, SLOT >> 16
    ADD   r1, r2
    SETT  r1
    MOVI  r3, 0                          ; characters
    LDLC  11
    WAITP RX, 0                          ; the response's first start bit
    JNZ   lost
rxchar:                                  ; each bit read 0.4 of the way in, so that after the
    RDTIME r1                            ; stop bit's sample there is room to be listening
    ADDI  r1, S04 - 4                    ; before the next start bit (the edge is seen late)
    SETT  r1
rxbit:
    SAMPLE PIN_RX, LSB
    ADDT  TBIT
    DJNZ  rxbit
    ADDT  TBIT                           ; the next start bit by 1.4 bit times after the stop bit
    ADDI  r3, 1
    LDLC  11
    GETI  r1                             ; [31:21] start, data, parity, stop
    STT   r1, r3, RXB - 1                ; only this between the stop bit's sample and listening
    WAITP RX, 0
    JNZ   ended
    CMPI  r3, MAXO + 6
    JNZ   rxchar
    JMP   lost                           ; too long

ended:                                   ; r3 characters
    MOVI  r2, 0
check:                                   ; start 0, stop 1, even parity; to the octet
    LDT   r1, r2, RXB
    SHR   r1, 21                         ; [0] start, [8:1] data, [9] parity, [10] stop
    TSTI  r1, 1
    JNZ   lost
    TSTI  r1, 0x400
    JZ    lost
    SHR   r1, 1
    SHL   r1, 23
    SHR   r1, 23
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
    JNZ   lost
    LDT   r1, r2, RXB
    SHR   r1, 22
    SHL   r1, 24
    SHR   r1, 24
    STT   r1, r2, RXB
    ADDI  r2, 1
    CMP   r2, r3
    JNZ   check
    MOVI  r0, 0
    LDT   r1, r0, RXB                    ; the start delimiter
    CMPI  r1, 0xE5
    JNZ   framed
    CMPI  r3, 1
    JNZ   lost
    MOVI  r1, 0x100                      ; SC
    JMP   reply
framed:                                  ; r2 the first octet's place, r0 the octets
    MOVI  r2, 1
    MOVI  r0, 3
    CMPI  r1, 0x10
    JZ    sized
    MOVI  r0, 11
    CMPI  r1, 0xA2
    JZ    sized
    CMPI  r1, 0x68
    JNZ   lost
    MOVI  r2, 0
    LDT   r0, r2, RXB + 1                ; LE
    LDT   r1, r2, RXB + 2                ; LEr
    CMP   r0, r1
    JNZ   lost
    LDT   r1, r2, RXB + 3
    CMPI  r1, 0x68
    JNZ   lost
    CMPI  r0, 3
    JC    lost
    CMPI  r0, MAXO + 1
    JNC   lost
    MOVI  r2, 4
sized:
    MOVI  r1, 0
    STT   r2, r1, S_P
    STT   r0, r1, S_M
    ADD   r0, r2                         ; the FCS's place
    MOV   r1, r0
    ADDI  r1, 2
    CMP   r1, r3
    JNZ   lost                           ; the characters are not the telegram's
    LDT   r1, r0, RXB + 1
    CMPI  r1, 0x16
    JNZ   lost                           ; ED
    MOV   r3, r0
    MOVI  r1, 0
sum:
    LDT   r0, r2, RXB
    ADD   r1, r0
    ADDI  r2, 1
    CMP   r2, r3
    JNZ   sum
    SHL   r1, 24
    SHR   r1, 24
    LDT   r0, r3, RXB
    CMP   r0, r1
    JNZ   lost                           ; FCS
    MOVI  r0, 0                          ; good: the status, then the octets
    LDT   r1, r0, S_M
    LDT   r2, r0, S_TX
    SHL   r2, 12
    OR    r2, r1
    PUSH  r2
    LDT   r2, r0, S_P
    MOV   r3, r2
    ADD   r3, r1
pack:
    CMP   r2, r3
    JZ    request
    MOVI  r0, 0
    LDLC  4
four:
    SHL   r0, 8
    CMP   r2, r3
    JZ    pad
    LDT   r1, r2, RXB
    OR    r0, r1
    ADDI  r2, 1
pad:
    DJNZ  four
    PUSH  r0
    JMP   pack

lost:                                    ; no valid response: again, or give up
    MOVI  r0, 0
    LDT   r1, r0, S_RETRY
    CMPI  r1, MAX_RETRY
    JZ    failed
    ADDI  r1, 1
    STT   r1, r0, S_RETRY
    JMP   send
failed:
    MOVI  r1, 0x200
    JMP   reply
noreply:
    MOVI  r1, 0x400
reply:                                   ; r1 the status but for the transmissions
    MOVI  r0, 0
    LDT   r2, r0, S_TX
    SHL   r2, 12
    OR    r1, r2
    PUSH  r1
    JMP   request

uart:                                    ; r1 = the UART frame of the octet r1[7:0]; uses r0, r3
    SHL   r1, 24
    SHR   r1, 24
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
    SHR   r3, 22                         ; even parity at bit 9
    SHL   r1, 1
    OR    r1, r3
    ADDI  r1, 0x400                      ; the stop bit
    RET
