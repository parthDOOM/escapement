; 10BASE-T Ethernet transmitter on the line unit: normal link pulses every 16 ms
; while idle, and each frame the host sends as one packet on the wire: preamble, SFD, the
; frame, its CRC-32 frame check sequence and the end-of-transmission pulse (TP_IDL).
; TD+ on pin TDP and TD- on pin TDN, through a 10BASE-T transformer (or an RJ45 jack with
; magnetics) and series resistors; the pins are released between transmissions.
;
; The line unit does all the bit work (19-LINE-UNIT, the extended configuration): each
; bit is two Manchester cells of 2 ticks (50 ns at 40 MHz, so 10 Mb/s exactly), seven
; prefix bytes 0x55 and the SFD 0xD5 as the header, CRC-32 (0x04C11DB7, from all ones,
; inverted) over the frame only, three bit times of TD+ high, then release. A link pulse
; is a second configuration with no prefix, header or data: one bit time (100 ns) high.
;
; Host (POP): a frame's length in bytes (60..960, padding included), then
; its bytes as little-endian words (byte 0 in [7:0]), destination address first, no FCS.
; Host (PUSH): the line unit's status once the frame is on the wire (job SEND, cause 0).
; Normal link pulses continue while the host supplies a frame or waits to read its status.
; IEEE Std 802.3-2012, Table 4-2 and 14.2.1.1: 96 bit times between frames, 8..24 ms of
; silence before a link pulse. 14.3.1.2.1 gives the analogue templates for TP_IDL and NLP.

.default CTX, 0
.default TDP, 0
.default TDN, 1
.default CLK_KHZ, 40000
.assert CLK_KHZ == 40000, 10BASE-T needs Manchester half-bits of exactly 2 ticks (40 MHz)
.default TB, 0xF0                           ; tape: the two configurations (10 words)
.default FB, 0x00                           ; frame buffer: up to 240 words (960 bytes)
.equ GAP, CLK_KHZ * 16                      ; 16 ms between link pulses
.equ IPG, 96 * (CLK_KHZ // 10000)           ; MAC interpacket gap, in ticks
.equ LEAD, 64
.equ POLLS, (GAP - 100) // 12               ; empty mailbox polls, 12 ticks each
.equ W0P, TDP | (TDN << 3) | (1 << 9) | (1 << 11) | (1 << 16) | (1 << 20)    ; a pulse
.equ W0F, TDP | (TDN << 3) | (1 << 9) | (1 << 11) | (3 << 16) | (1 << 20) | (0x55 << 24)
.equ W1E, 2                                 ; a cell: 2 ticks
.equ W2P, 1 << 25                           ; ext, no CRC
.equ W2F, 0x1DB7 | (1 << 16) | (1 << 17) | (1 << 18) | (1 << 25)   ; CRC-32 low half, header
.equ W3E, 1 | (1 << 3) | (2 << 11)          ; two cells: a 0 is high-low, a 1 low-high
.equ W4P, 1 << 19                           ; end symbols L = 1, no J
.equ W4F, 0x04C1 | (6 << 16) | (1 << 19)    ; CRC-32 high half, the prefix 7 times
.equ CFGP, TB
.equ CFGF, TB + 5

.entry CTX, main
.own   TDP, CTX
.own   TDN, CTX
.tape  CFGP, W0P, W1E, W2P, W3E, W4P
.tape  CFGF, W0F, W1E, W2F, W3E, W4F

main:
    MOVI  r0, CFGP
    MOVHI r0, 0x3000
    LINE  r0                 ; CONFIG: link pulses, this context owns the line unit
    ADDT  0xFFFFFF
    GETL  r1                 ; tmr = the end of the CONFIG
    CALL  pulse
poll:
    RXREADY                  ; Z: no word from the host
    JNZ   frame
    DJNZ  poll
    CALL  pulse
    JMP   poll

frame:
    POP   r1                 ; length in bytes
    CMPI  r1, 961            ; over 960 (the buffer): refused, the context stops (HALT) before
    JNC   refuse             ; a store can reach the configurations (escert proves it)
    CMPI  r1, 60             ; 64 bytes on the wire including the four-byte FCS
    JC    refuse
    MOV   r3, r1
    ADDI  r3, 3
    SHR   r3, 2
    ADDI  r3, FB             ; r3 = the buffer's end
    MOVI  r0, FB
store:
    CALL  word
    STT   r2, r0, 0
    ADDI  r0, 1
    CMP   r0, r3
    JC    store              ; while r0 < the end
    MOVI  r0, CFGF
    MOVHI r0, 0x3000
    LINE  r0                 ; CONFIG: frames
    RDTIME r0                ; the host could have taken any time supplying words
    SETT  r0
    ADDT  0xFFFFFF
    GETL  r2                 ; tmr = the end of the CONFIG
    SHL   r1, 3              ; bits
    MOV   r0, r1
    SHL   r0, 25
    SHR   r0, 17             ; (bits mod 128) << 8
    SHR   r1, 7
    SHL   r1, 24             ; (bits / 128) << 24
    OR    r0, r1
    MOVI  r1, FB | 0x8000    ; stream word, append the CRC
    MOVHI r1, 0xD5           ; the header: the SFD
    OR    r0, r1
    ADDT  LEAD
    SEND  r0                 ; the frame at tmr
frame_done:
    ADDT  0xFFFFFF
    GETL  r1                 ; tmr = its end (TP_IDL done, pins released)
    JNZ   frame_done
    ADDT  IPG
    WAITT                   ; leave a full MAC gap even with the next frame queued
    MOVI  r0, CFGP
    MOVHI r0, 0x3000
    LINE  r0                 ; back to link pulses
    ADDT  0xFFFFFF
    GETL  r2
    LDLC  POLLS
report:
    TXREADY
    JNZ   push
    DJNZ  report
    CALL  pulse
    JMP   report
push:
    PUSH  r1
    JMP   poll

; The mailbox is polled through the whole frame load. Keep the gap counter across words.
word:
    RXREADY
    JNZ   pop
    DJNZ  word
    RDTIME r2                ; a fresh deadline even after a long pause
    SETT  r2
    ADDT  LEAD
    MOVI  r2, 0
    SEND  r2
word_pulse_done:
    ADDT  0xFFFFFF
    GETL  r2
    JNZ   word_pulse_done
    LDLC  POLLS
    JMP   word
pop:
    POP   r2
    RET

pulse:
    RDTIME r2
    SETT  r2
    ADDT  LEAD
    MOVI  r2, 0
    SEND  r2
pulse_done:
    ADDT  0xFFFFFF
    GETL  r2
    JNZ   pulse_done
    LDLC  POLLS
    RET
refuse:
    HALT                     ; outside 60..960, nothing is sent and the host sees HALT
