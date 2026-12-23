; SDI-12 sensor, the link layer: the chip is a sensor's SDI-12 interface. It wakes on a break,
; receives the data recorder's commands, answers acknowledge active (a!), address query (?!)
; and change address (aAb!) itself, passes every other command addressed to it to the host and
; sends the host's answer in the response window, and sends the host's service requests.
; Reference: SDI-12 Support Group, "SDI-12: A Serial-Digital Interface Standard for
; Microprocessor-Based Sensors", Version 1.4, 20 February 2023: 3.1 (one data line, negative
; logic: marking = 1), 4.0 (a break, then a command; other sensors ignore it), 4.1 (1200
; baud; 1 start bit, 7 data bits LSB first, even parity, 1 stop bit), 4.3 (addresses), 4.4
; and Table 5 (commands and responses; a response is the address, the rest, <CR><LF>), 4.4.6
; (the service request a<CR><LF>), 7.0 (timing, +/-0.40 ms unless stated).
;
;   pin PIN (0): the data line, at logic level (1 = marking, 0 = spacing). Released, the
;   board's pull-up holds it marking; the chip drives it only while it answers. A level
;   shifter and the SDI-12 interface circuit (appendix A) make the bus voltages.
; Context CTX (0). Clock CLK_KHZ (25 MHz by default; 4 to 50 MHz).
;
; Timing (7.0):
;   break: spacing for BRK_US (9 ms by default) is a break; a sensor must not take less than
;     6.5 ms for one and must take more than 12 ms as one. Then 8.33 ms of marking (less the
;     0.40 ms tolerance: 7.93 ms) before the sensor looks for an address.
;   command: each character's bits are sampled in their middles, timed from its start bit's
;     falling edge; start, stop and even parity are checked. A gap over GAP_MS (3 ms) between
;     characters (the recorder's is 1.66 ms at most) ends the command unanswered.
;   response: the line is driven marking from the command's end, and the response's first
;     start bit begins RESP_US (9 ms by default) after the end of the command's last stop bit
;     (the window is 8.33 ms - 0.40 to 15 ms + 0.40). Characters follow with no gap. The line
;     is released at the end of the last stop bit (7.5 ms allowed).
;   standby: after a command for another address, or 96 ms of marking (24 polls of 4 ms;
;     the recorder may send without a break for 87 ms, and the sensor must sleep by 100.4
;     ms). Only a break wakes it.
;
; Commands (Table 5): "a!" -> a<CR><LF>; "?!" -> a<CR><LF>; "aAb!" with b in 0-9, A-Z, a-z
; -> b<CR><LF>, b the new address (told to the host). Any other command for this address, up
; to CMD_MAX characters with its "!", goes to the host, and its answer's body (what follows
; the address, before <CR><LF>) is sent; if the host gives none in time, nothing is sent and
; the recorder retries (7.2). A character with a parity, start or stop error ends the command
; unanswered; the sensor stays awake for the retry. "?" is the address query's address alone:
; any other command to it ("?M!") is for no sensor, and none answers.
;
; Host (mailbox, context CTX), words with the kind in [31:24]:
;   in:   1: set the address to the character in [7:0] (0-9, A-Z, a-z; others ignored)
;         2: the answer to the command last passed up: [7:0] = n bytes of body (0 to
;            RSP_MAX), then ceil(n / 4) words, four bytes each, the first in [31:24]
;         3: send a service request, a<CR><LF>, now (4.4.6); the sensor then stays awake
;   out:  1: a command: [7:0] = n characters (address and "!" included), then ceil(n / 4)
;            words, four characters each, the first in [31:24]
;         2: the address was changed by aAb!: [7:0] = the new address; not said if the host's
;            mailbox is full
; The host is served while the sensor waits (asleep or awake); its answer to a command
; must arrive by RESP_US - 1 ms after the command. Answers the host sends before it has the
; command are to an earlier one: they are dropped. The bus is shared, so the line is never
; held for a host that has stopped: a command it does not take before the response is due, or an
; answer whose words stop coming, is given up and the line let go. A word whose top byte is 1
; or 2 always starts something new, either way (the characters are 21h and up), so after a
; command cut short the host finds its place again.

.default CTX, 0
.default PIN, 0
.default CLK_KHZ, 25000
.default ADDR, 0x30                        ; "0", the address at manufacture (4.3)
.default BRK_US, 9000
.default RESP_US, 9000
.default GAP_MS, 3
.equ DM, 1 << PIN
.equ B, (CLK_KHZ * 1000 + 600) // 1200     ; ticks a bit
.equ HB, B // 2
.equ MS, CLK_KHZ                           ; ticks a millisecond
.equ BRK_T, CLK_KHZ * BRK_US // 1000
.equ MARK_T, CLK_KHZ * 793 // 100          ; 8.33 ms - 0.40 (7.0's tolerance)
.equ RESP_T, CLK_KHZ * RESP_US // 1000
.equ GAP_T, GAP_MS * MS
.equ POLL_T, 4 * MS
.equ NPOLL, 24                             ; 96 ms awake with no command
.equ NPOLL_BRK, 22                         ; after a break's 8.33 ms of marking: 96.3 ms
.equ LATE_T, CLK_KHZ * (15000 - RESP_US) // 1000   ; how late the host may make the answer
.equ WAITN, (RESP_T - MS) // 12            ; polls of the host's answer (12 ticks each)
.equ LEAD, 24
.assert 4000 <= CLK_KHZ <= 50000, 4 to 50 MHz
.assert 8000 <= BRK_US <= 11500, a break between 6.5 and 12 ms and longer than a character's stop bit sample (7.9 ms)
.assert 8500 <= RESP_US <= 14500, the response window is 8.33 ms - 0.40 to 15 ms + 0.40
.assert 2 <= GAP_MS <= 20, a gap within a command over 1.66 ms
.assert WAITN <= 0xFFFF, the answer's wait fits the loop counter

; tape: one byte a word
.equ CMD, 0x00                             ; the command received
.equ CMD_MAX, 32
.equ RSPE, 0xE0                            ; a response is sent from RSPE - count to RSPE - 1
.equ RSP_MAX, 120                          ; the body (Table 5: <values> is 75 at most)
.equ ADDRW, 0xF0                           ; this sensor's address
.equ NW, 0xF1                              ; characters in the command
.equ PLANW, 0xF2                           ; the tick the response is due to start
.equ AWAKEW, 0xF3                          ; 1 awake, 0 in standby
.equ RNW, 0xF4                             ; the response's length
.equ TMPW, 0xF5                            ; a word on its way to the host
.assert CMD + CMD_MAX <= RSPE - RSP_MAX - 3, the command and the response buffers apart

.entry CTX, main
.span CTX
.own PIN, CTX
.tape ADDRW, ADDR
.tape AWAKEW, 0

main:
    ADDT  40
    EMIT  DM, DM, 0                    ; released: the pull-up holds the line marking

; ------------------------------------------------------------ standby: a break wakes it
standby:
    MOVI  r3, 0
    STT   r3, r3, AWAKEW
sb_poll:
    RDTIME r2
    SETT  r2
    ADDT  POLL_T
    WAITP DM, 0                        ; spacing
    JZ    sb_fall
    RXREADY
    JZ    sb_poll
    JMP   host
sb_fall:                               ; the line went to spacing
    RDTIME r1
    SETT  r1
    ADDT  BRK_T
    WAITP DM, DM                       ; marking again before BRK_T: not a break
    JZ    sb_end
brk:                                   ; a break: wait for its end
    RDTIME r1
    SETT  r1
    ADDT  0xFFFFFF
    WAITP DM, DM
    JNZ   brk
mark:                                  ; 8.33 ms of marking before the address
    RDTIME r1
    SETT  r1
    ADDT  MARK_T
    WAITP DM, 0
    JZ    sb_fall                      ; spacing again first: perhaps another break
    MOVI  r3, NPOLL_BRK
    JMP   awake
sb_end:                                ; not a break: back to sleep, unless it was awake
    MOVI  r3, 0
    LDT   r0, r3, AWAKEW
    CMPI  r0, 0
    JZ    standby
    JMP   listen

; ------------------------------------------------------------ awake: listen for a command
listen:
    MOVI  r3, NPOLL
awake:                                 ; r3: polls left before standby
    MOVI  r0, 1
    MOVI  r1, 0
    STT   r0, r1, AWAKEW
lp:
    RDTIME r1
    SETT  r1
    ADDT  POLL_T
    WAITP DM, 0                        ; a start bit (or a break)
    JZ    rx
    RXREADY
    JNZ   host
    MOVI  r0, 1
    SUB   r3, r0
    JNZ   lp
    JMP   standby                      ; 96 ms of marking

; ------------------------------------------------------------ receive a command
rx:
    MOVI  r2, 0                        ; characters so far
rx_char:                               ; a start bit's falling edge has just been seen
    RDTIME r1
    SETT  r1
    ADDT  HB
    SAMPLE PIN, LSB                    ; the start bit's middle
    LDLC  9
rc:
    ADDT  B
    SAMPLE PIN, LSB                    ; data 0 to 6, parity, stop
    DJNZ  rc
    GETI  r0                           ; [22] start, [29:23] data, [30] parity, [31] stop
    MOV   r1, r0
    SHR   r1, 31
    JZ    framing                      ; stop bit not marking: perhaps a break
    MOV   r1, r0
    SHR   r1, 22
    TSTI  r1, 1
    JNZ   skip                         ; start bit not spacing
    MOV   r1, r0
    SHL   r1, 1
    SHR   r1, 24                       ; data and parity, 8 bits
    MOV   r3, r1
    SHR   r3, 4
    XOR   r1, r3
    MOV   r3, r1
    SHR   r3, 2
    XOR   r1, r3
    MOV   r3, r1
    SHR   r3, 1
    XOR   r1, r3
    TSTI  r1, 1
    JNZ   skip                         ; parity not even
    SHL   r0, 2
    SHR   r0, 25                       ; the character
    STT   r0, r2, CMD
    ADDI  r2, 1
    CMPI  r2, 1
    JNZ   rx_more
    CMPI  r0, 0x3F                     ; "?": the address query's address
    JZ    rx_more
    MOVI  r3, 0
    LDT   r1, r3, ADDRW
    CMP   r0, r1
    JNZ   standby                      ; another sensor's command (7.0: to standby)
rx_more:
    CMPI  r0, 0x21                     ; "!": the command's end
    JZ    cmd_end
    CMPI  r2, CMD_MAX
    JZ    skip
    ADDT  B - HB + GAP_T               ; tmr was the stop bit's middle
    WAITP DM, 0                        ; the next start bit
    JZ    rx_char
    JMP   listen                       ; the command broke off: unanswered

framing:                               ; a character whose stop bit was spacing
    ADDT  BRK_T - 9 * B - HB           ; from its start bit's edge, BRK_T
    WAITP DM, DM
    JNZ   brk                          ; still spacing: a break
skip:                                  ; drop the command; listen once the line is quiet
    RDTIME r1
    SETT  r1
    ADDT  GAP_T
    WAITP DM, 0
    JNZ   listen                       ; GAP_T of marking
    RDTIME r1
    SETT  r1
    ADDT  0xFFFFFF
    WAITP DM, DM
    JMP   skip

; ------------------------------------------------------------ a command: answer it
cmd_end:                               ; r2 characters, the last "!"
    MOVI  r3, 0
    STT   r2, r3, NW
    RDTIME r1                          ; (within a few ticks of the stop bit's middle)
    MOV   r0, r1
    ADDI  r1, LEAD
    SETT  r1
    EMIT  DM, DM, DM                   ; drive the line marking until the response
    MOVI  r3, (B - HB + RESP_T) & 0xFFFF
    MOVHI r3, (B - HB + RESP_T) >> 16
    ADD   r0, r3
    MOVI  r3, 0
    STT   r0, r3, PLANW                ; the response's first start bit
    LDT   r1, r3, ADDRW
    CMPI  r2, 2
    JNZ   c_long
    MOVI  r2, 0                        ; "a!" or "?!": no body
    JMP   rsp_head
c_long:
    LDT   r0, r3, CMD
    CMPI  r0, 0x3F
    JZ    release                      ; "?" is only for "?!": no answer
    CMPI  r2, 4
    JNZ   c_host
    LDT   r0, r3, CMD + 1
    CMPI  r0, 0x41                     ; "A": change address
    JNZ   c_host
    LDT   r0, r3, CMD + 2              ; b
    CALL  valid
    JNZ   release                      ; not an address: no answer
    STT   r0, r3, ADDRW
    MOVI  r1, 2 << 8
    SHL   r1, 16
    OR    r1, r0
    TXREADY
    JZ    c_told                       ; no room: the recorder's answer does not wait for it
    PUSH  r1                           ; tell the host
c_told:
    MOV   r1, r0                       ; the response is the new address
    MOVI  r2, 0
    JMP   rsp_head
c_host:                                ; first what the host sent before this command
    RXREADY
    JZ    c_pass
    POP   r0
    MOV   r1, r0
    SHR   r1, 24
    CMPI  r1, 1
    JNZ   c_host                       ; an answer (to an earlier command) or its characters
    SHL   r0, 24
    SHR   r0, 24
    CALL  valid
    JNZ   c_host
    MOVI  r3, 0
    STT   r0, r3, ADDRW
    JMP   c_host
c_pass:                                ; pass the command up and wait for the answer
    MOVI  r0, 1 << 8
    SHL   r0, 16
    OR    r0, r2
    CALL  put
    MOVI  r1, 0                        ; character index
c_word:
    MOVI  r0, 0
    LDLC  4
c_pack:
    SHL   r0, 8
    CMP   r1, r2
    JNC   c_pad                        ; past the end: zero
    LDT   r3, r1, CMD
    OR    r0, r3
c_pad:
    ADDI  r1, 1
    DJNZ  c_pack
    CALL  put
    CMP   r1, r2
    JC    c_word
    LDLC  WAITN
c_wait:
    RXREADY
    JNZ   c_got
    DJNZ  c_wait
    JMP   release                      ; no answer in time
c_got:
    POP   r0
    MOV   r1, r0
    SHR   r1, 24
    CMPI  r1, 2
    JNZ   c_other
    SHL   r0, 24
    SHR   r0, 24                       ; n
    MOV   r2, r0
    MOVI  r3, 0
    LDT   r1, r3, ADDRW
    CMPI  r2, RSP_MAX + 1
    JC    rsp_head
    JMP   release                      ; too long: send nothing (its words are dropped as they come)
c_other:                               ; a host word of another kind while waiting
    CMPI  r1, 1
    JNZ   c_wait_on                    ; (a service request now is dropped)
    SHL   r0, 24
    SHR   r0, 24
    CALL  valid
    JNZ   c_wait_on
    MOVI  r3, 0
    STT   r0, r3, ADDRW
c_wait_on:
    JMP   c_wait                       ; (lc, the polls left, is kept)

put:                                   ; r0 to the host; if its mailbox stays full until the
    TXREADY                            ; response is due, the command is given up. Uses r3
    JNZ   p_push
    MOVI  r3, 0
    STT   r0, r3, TMPW
    LDT   r0, r3, PLANW
    RDTIME r3
    SUB   r3, r0
    SHR   r3, 31
    JZ    release                      ; PLANW has come
    MOVI  r3, 0
    LDT   r0, r3, TMPW
    JMP   put
p_push:
    PUSH  r0
    RET

; ------------------------------------------------------------ build and send a response
; r1 the address character, r2 the body's length; the body comes from the host's words
; (ceil(r2 / 4) of them). The response is the address, the body, CR, LF, written to
; RSPE - (r2 + 3) .. RSPE - 1 and sent from PLANW on.
rsp_head:
    MOVI  r3, 0
    MOV   r0, r2
    ADDI  r0, 3
    STT   r0, r3, RNW                  ; the response's length
    SUB   r3, r0                       ; r3 = -(r2 + 3)
    STT   r1, r3, RSPE                 ; the address
    ADDI  r3, 1
rb_word:
    CMPI  r2, 0
    JZ    rsp_tail
rb_get:                                ; the answer's next word, by the end of the window
    RXREADY
    JNZ   rb_got
    MOVI  r1, 0
    LDT   r1, r1, PLANW
    ADDI  r1, LATE_T & 0xFFFF
    MOVI  r0, 0
    MOVHI r0, LATE_T >> 16
    ADD   r1, r0
    RDTIME r0
    SUB   r0, r1
    SHR   r0, 31
    JNZ   rb_get
    JMP   release
rb_got:
    POP   r0
    LDLC  4
rb_byte:
    CMPI  r2, 0
    JZ    rb_pad                       ; the last word's padding
    MOV   r1, r0
    SHR   r1, 24
    STT   r1, r3, RSPE
    ADDI  r3, 1
    MOVI  r1, 1
    SUB   r2, r1
rb_pad:
    SHL   r0, 8
    DJNZ  rb_byte
    JMP   rb_word
rsp_tail:
    MOVI  r0, 0x0D
    STT   r0, r3, RSPE
    MOVI  r0, 0x0A
    STT   r0, r3, RSPE + 1
    MOVI  r3, 0
    LDT   r0, r3, RNW
    SUB   r3, r0                       ; r3 = -count
    MOVI  r1, 0
    LDT   r0, r1, PLANW
    SETT  r0
    WAITT                              ; the response's time
    RDTIME r2
    SUB   r2, r0                       ; how late (the host's answer came in late)
    SHR   r2, 8
    CMPI  r2, LATE_T >> 8
    JNC   release                      ; past the window: send nothing
send:                                  ; r3 = -count: the characters at RSPE + r3
    LDT   r0, r3, RSPE
    MOV   r1, r0
    MOV   r2, r1
    SHR   r2, 4
    XOR   r1, r2
    MOV   r2, r1
    SHR   r2, 2
    XOR   r1, r2
    MOV   r2, r1
    SHR   r2, 1
    XOR   r1, r2
    SHL   r1, 31
    SHR   r1, 23                       ; [8]: even parity over the 7 data bits
    SHL   r0, 1                        ; [0] start (spacing), [7:1] data
    OR    r0, r1
    MOVI  r1, 0x200                    ; [9] stop (marking)
    OR    r0, r1
    LDSH  r0
    LDLC  10
    WAITT                              ; the last character's stop bit has lasted one bit
    RDTIME r1                          ; this one starts LEAD ticks later
    ADDI  r1, LEAD
    SETT  r1
s_bit:
    EMITX DM, LSB, DM
    ADDT  B
    DJNZ  s_bit
    ADDI  r3, 1
    JNZ   send
    EMIT  DM, DM, 0                    ; released at the end of the last stop bit
    WAITT                              ; (an empty queue before listening again)
    JMP   listen

release:                               ; no answer: let the line go
    RDTIME r1
    ADDI  r1, LEAD
    SETT  r1
    EMIT  DM, DM, 0
    WAITT
    JMP   listen

valid:                                 ; Z = 1 if r0 is 0-9, A-Z or a-z (4.3); uses r1
    CMPI  r0, 0x30
    JC    v_no
    CMPI  r0, 0x3A
    JC    v_yes
    CMPI  r0, 0x41
    JC    v_no
    CMPI  r0, 0x5B
    JC    v_yes
    CMPI  r0, 0x61
    JC    v_no
    CMPI  r0, 0x7B
    JC    v_yes
v_no:
    MOVI  r1, 1                        ; Z = 0
    RET
v_yes:
    MOVI  r1, 0                        ; Z = 1
    RET

; ------------------------------------------------------------ the host, between commands
host:                                  ; a word is waiting; r3 (the polls left) is kept
    POP   r0
    MOV   r1, r0
    SHR   r1, 24
    CMPI  r1, 1
    JZ    h_addr
    CMPI  r1, 3
    JZ    h_sr
    JMP   h_back                       ; an answer that came too late, or its characters
h_addr:
    SHL   r0, 24
    SHR   r0, 24
    CALL  valid
    JNZ   h_back
    MOVI  r2, 0
    STT   r0, r2, ADDRW
h_back:
    MOVI  r2, 0
    LDT   r0, r2, AWAKEW
    CMPI  r0, 0
    JZ    sb_poll
    JMP   lp
h_sr:                                  ; a service request: a<CR><LF> now (4.4.6)
    MOVI  r3, 0
    RDTIME r0
    ADDI  r0, LEAD
    STT   r0, r3, PLANW
    SETT  r0
    EMIT  DM, DM, DM                   ; drive the line marking
    LDT   r1, r3, ADDRW
    MOVI  r2, 0
    JMP   rsp_head
