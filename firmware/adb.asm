; Apple Desktop Bus device: the one-wire bus of Macintosh keyboards and mice. Held-out round 3, written 2027-01-01 from
; the brief heldout/round3/briefs/adb.md (Microchip AN591; Inside Macintosh: Devices, chapter 5).
;
;   pin PIN_ADB (0)   in/out, open drain, pulled up on the board
; Context CTX (0). ADDR (3): the address after a reset. HID (1): the handler ID. Clock CLK_KHZ: 4 to 50 MHz.
;
; What it does:
; - A low of 700 to 900 us is an attention, 2.75 ms or more a reset. Eight bits follow an attention, each read 49.5 us
;   after its fall, and the command is worked out during the low of the stop bit.
; - Talk 0 sends the host's word if there is one, talk 3 the register. The start bit comes 200 us after the line rose.
;   Talk 1 and 2, listen 0 and 1 and the reserved commands are ignored.
; - Within 15 us of each time it lets go the line has to be high, or the answer ends there. If the line falls before the
;   start bit, there is no answer. Both are a collision: the word is kept, and after a talk 3 FE does not move the device.
; - With a word waiting, a command for another address gets a service request: low to 300 us after the stop bit's fall.
; - The word is taken from the mailbox at the stop bit of a command. A reset drops it and the two that may wait behind it.
; - In talk 3 the address field is four bits of the tick counter.
;
; Host (mailbox, context CTX):
;   host -> chip: [15:0] data for register 0
;   chip -> host: [31:28] = 1: register 0 was sent, [15:0] its data; 2: the host wrote [15:0] to register 2;
;                 3: the address is now [3:0]; 4: reset. A word is lost if two are still unread.
.default CTX, 0
.default CLK_KHZ, 25000
.default PIN_ADB, 0
.default ADDR, 3
.default HID, 1
.equ ADB, 1 << PIN_ADB
.equ FAR, 0xFFFFFF
.equ T35, 35 * CLK_KHZ // 1000
.equ T65, 65 * CLK_KHZ // 1000
.equ T100, CLK_KHZ // 10
.equ T_LOOK, 15 * CLK_KHZ // 1000          ; after letting go: the line has to be high by then
.equ T_MID, 99 * CLK_KHZ // 2000 - 10      ; an RDTIME right after WAITP and JNZ is 11.5 late, a SAMPLE looks 2 back
.equ T_LOW, 90 * CLK_KHZ // 1000           ; no bit is low for so long
.equ T_NEXT, 200 * CLK_KHZ // 1000         ; from one fall to the next
.equ T_ANS, 200 * CLK_KHZ // 1000 - 12
.equ LEAD, 32
.equ T_SRQ, 300 * CLK_KHZ // 1000 - 12
.equ SOON, 140                             ; ticks after the stop bit's fall: the service request begins
.equ A0, 700 * CLK_KHZ // 1000
.equ A1, 900 * CLK_KHZ // 1000
.equ R0, 2750 * CLK_KHZ // 1000
.equ T_RISE, 600 * CLK_KHZ // 1000         ; the stop bit, or another device's service request, is over by then
.equ T_DATA, 400 * CLK_KHZ // 1000         ; after a listen the host begins within 240 us
.assert 4000 <= CLK_KHZ <= 50000, 4 to 50 MHz
.assert 0 < ADDR < 16, a device has an address from 1 to 15
.assert 0 <= HID < 256, a handler ID is a byte
.entry CTX, main
.own PIN_ADB, CTX
.od PIN_ADB

; r5: [31:28] address, [18] service requests on, [17] the last talk 3 met another device, [16] a word waits, [15:0] the word
main:
    ADDT  40
    EMIT  ADB, ADB, ADB
    MOVI  r5, 0
    MOVHI r5, ADDR << 12 | 4
idle:                           ; the line has to be high before a low counts
    RDTIME r1
    SETT  r1
    ADDT  FAR
    WAITP ADB, ADB
    JNZ   idle
fall:
    RDTIME r1
    SETT  r1
    ADDT  FAR
    WAITP ADB, 0
    JNZ   fall
    RDTIME r2
low:                            ; low since r2
    SETT  r2
    ADDT  A0
    WAITP ADB, ADB
    JZ    idle
    ADDT  A1 - A0
    WAITP ADB, ADB
    JZ    attn
    ADDT  R0 - A1
    WAITP ADB, ADB
    JZ    idle
long:
    RDTIME r1
    SETT  r1
    ADDT  FAR
    WAITP ADB, ADB
    JNZ   long
reset:
    MOVI  r5, 0
    MOVHI r5, ADDR << 12 | 4
    RXREADY
    JZ    none
    POP   r0
    RXREADY
    JZ    none
    POP   r0
none:
    MOVI  r0, 0
    MOVHI r0, 0x4000
tell:                           ; nothing is due here
    TXREADY
    JZ    idle
    PUSH  r0
    JMP   idle

attn:
    RDTIME r1
    SETT  r1
    ADDT  T_NEXT
    LDLC  8
    CALL  bits
    WAITP ADB, 0
    JNZ   idle
    RDTIME r2                   ; the stop bit's fall + 10 to 13
    GETI  r0                    ; [7:0] the command
    MOV   r1, r5
    SHL   r1, 16
    JC    full
    RXREADY
    JZ    full                  ; there is none
    POP   r1
    SHL   r1, 16
    SHR   r1, 16
    OR    r5, r1
    MOVI  r1, 0
    MOVHI r1, 1
    OR    r5, r1
full:
    TSTI  r0, 15
    JZ    reset
    MOV   r1, r5
    SHR   r1, 28
    MOV   r3, r0
    SHL   r3, 24
    SHR   r3, 28
    CMP   r1, r3
    JZ    mine
    MOV   r1, r5
    SHL   r1, 14
    JNC   idle                  ; service requests are off
    SHL   r1, 2
    JNC   idle                  ; no word
    SETT  r2
    ADDT  SOON
    EMIT  ADB, 0, ADB
    ADDT  T_SRQ - SOON
    EMIT  ADB, ADB, ADB
    WAITT
    JMP   idle

mine:
    MOV   r4, r0
    SHL   r4, 30
    SHR   r4, 30                ; the register
    TSTI  r0, 8
    JZ    flush
    TSTI  r0, 4
    JZ    listen
    CMPI  r4, 0
    JNZ   talk3
    MOV   r0, r5
    SHL   r0, 16
    JNC   idle                  ; nothing to say
    SHR   r0, 1
    JMP   talk
talk3:
    CMPI  r4, 3
    JNZ   idle
    MOVI  r0, 0x4000 | HID
    MOV   r1, r5
    SHL   r1, 13
    SHR   r1, 31
    SHL   r1, 13
    OR    r0, r1
    RDTIME r1
    SHL   r1, 24
    SHR   r1, 28
    SHL   r1, 8
    OR    r0, r1
    SHL   r0, 15
talk:                           ; r0: [30:15] the two bytes, [14] the stop bit 0
    MOVI  r1, 0
    MOVHI r1, 0x8000
    OR    r0, r1
    SETT  r2
    ADDT  T_RISE
    WAITP ADB, ADB
    JNZ   low
    RDTIME r1                   ; the rise + 10 to 13
    SETT  r1
    ADDT  T_ANS - LEAD
    WAITP ADB, 0
    JZ    clash                 ; another device is first
    ADDT  LEAD
    LDLC  18
send:
    EMIT  ADB, 0, ADB
    SHL   r0, 1
    JNC   zero
    ADDT  T35
    EMIT  ADB, ADB, ADB
    WAITT
    ADDT  T_LOOK
    WAITP ADB, ADB
    JNZ   clash
    ADDT  T100 - T35 - T_LOOK
    DJNZ  send
    JMP   sent
zero:
    ADDT  T65
    EMIT  ADB, ADB, ADB
    WAITT
    ADDT  T_LOOK
    WAITP ADB, ADB
    JNZ   clash
    ADDT  T100 - T65 - T_LOOK
    DJNZ  send
sent:
    CMPI  r4, 0
    JNZ   sent3
    MOV   r0, r5
    MOVHI r0, 0x1000
    SHR   r5, 17                ; the word is gone
    SHL   r5, 17
    JMP   tell
sent3:
    MOVI  r1, 0xFFFF
    MOVHI r1, 0xFFFD
    AND   r5, r1
    JMP   idle
clash:
    RDTIME r2
    CMPI  r4, 0
    JZ    low
    MOVI  r1, 0
    MOVHI r1, 2
    OR    r5, r1
    JMP   low                   ; it may be an attention

flush:
    CMPI  r4, 1
    JNZ   idle
    SHR   r5, 17
    SHL   r5, 17
    JMP   idle

listen:
    SETT  r2
    ADDT  T_RISE
    WAITP ADB, ADB
    JNZ   low
    RDTIME r1
    SETT  r1
    ADDT  T_DATA
    LDLC  18
    CALL  bits
    GETI  r0                    ; [17] start bit, [16:1] the two bytes, [0] stop bit
    TSTI  r0, 1
    JNZ   idle
    SHL   r0, 15
    JNC   idle
    SHR   r0, 16
    CMPI  r4, 2
    JNZ   listen3
    MOVHI r0, 0x2000
    JMP   tell
listen3:
    CMPI  r4, 3
    JNZ   idle
    TSTI  r0, 0xFF
    JZ    both
    MOV   r1, r0
    SHL   r1, 24
    SHR   r1, 24
    CMPI  r1, 0xFE
    JNZ   idle
    MOV   r1, r5
    SHL   r1, 15
    JC    idle                  ; the last talk 3 met another device
    JMP   move
both:
    MOVI  r1, 0xFFFF
    MOVHI r1, 0xFFFB
    AND   r5, r1
    MOV   r1, r0
    SHL   r1, 18
    SHR   r1, 31
    SHL   r1, 18
    OR    r5, r1
move:
    SHL   r5, 4
    SHR   r5, 4
    SHL   r0, 20
    SHR   r0, 28                ; the new address
    MOV   r1, r0
    SHL   r1, 28
    OR    r5, r1
    MOVHI r0, 0x3000
    JMP   tell

; lc bits into ish, the first one's fall due by tick tmr. Back after the last one's rise, the next fall due by tick tmr.
bits:
    WAITP ADB, 0
    JNZ   idle
    RDTIME r2
    SETT  r2
    ADDT  T_MID
    SAMPLE PIN_ADB, MSB
    WAITT                       ; else a line that only twitches leaves the sample queued behind the next fall
    ADDT  T_LOW - T_MID
    WAITP ADB, ADB
    JNZ   low                   ; no bit: perhaps an attention
    ADDT  T_NEXT - T_LOW
    DJNZ  bits
    RET
