; HDMI-CEC adapter: the one-wire control bus of TVs, players and receivers. It follows
; every frame on the bus, acknowledges those sent to its logical address, notifies line
; errors, and sends the host's frames as an initiator, with arbitration, acknowledgement
; and retransmission. Context 0, the CEC line on pin 0 (open-drain, an external pull-up).
;
; Written from the HDMI Specification 1.3 (22 June 2006), Supplement 1, Consumer
; Electronics Control (the later CEC texts are for adopters and were not read). 5.2.1:
; start bit low 3.7 ms (3.5-3.9) of 4.5 ms (4.3-4.7). 5.2.2: data bit 2.4 ms, the next
; starting 2.05-2.75 ms after; a 1 low 0.6 ms (0.4-0.8), a 0 low 1.5 ms (1.3-1.7); safe
; sample 0.85-1.25 ms, here 1.05 ms. 6: a block is 8 bits MSB first, EOM and ACK; a
; follower acknowledges a frame to it by holding the ACK bit low until 1.5 ms.
;
; Receiving, every bit is checked against those windows (the low part of a bit over by
; 1.75 ms, a little past 1.7: a receiver may be lenient); a bit outside them drops the
; frame and the adapter waits for a free bus. A falling edge under 2.05 ms after the
; last is a line error (7.4): the adapter notifies it, holding the line low 3.6 ms (1.5
; bit periods; 1.4-1.6) from the early edge as seen. Not notified: an early edge between
; a 1's rise and its sample point, which reads as a 0 (the program waits on that sample,
; and an event queued before it would break the queue's order). The sample point, the
; acknowledgement and the notification are events anchored to the falling edge as WAITP
; saw it (at most 10 ticks, 0.4 us, after it reached the pin).
;
; Sending, the bits are events too: low at the bit start, at 0.6 ms the bit itself
; (EMITX: a 1 releases the line, a 0 holds it), a sample at 1.05 ms, released at 1.5 ms.
; A 1 sent and a 0 sampled in the initiator address is lost arbitration (9): the adapter
; stops and becomes a follower of the frame that won, from that bit on (acknowledging it
; if it is to us), and sends its own later. A 0 sampled for a 1 after it (such as a
; follower's error notification), a frame not acknowledged, or a broadcast refused is a
; failed attempt (7.1), retransmitted up to RETRIES times (at most 5).
;
; Signal free time (9.1, Table 4, counted from the start of the previous frame's final
; bit; after a notification, from its end): the bus must be released, then quiet for 7
; bit periods after our own frame (7.6 measured), 5 before a new frame (5.7 after a
; frame we followed), 3 after a failed attempt (3.6). Each is under its upper limit (10,
; 7, 5). A frame from the host taken while the bus was free keeps the free time counted
; so far if it is loaded within 1 ms; a start bit is low 3.5 ms, so none came unseen.
;
; Host to chip (POP): [31] = 1: set the logical address to [3:0]. Otherwise [4:0] = n,
; then n words, one byte each: a frame of n bytes (header first) to send, 1 to 16 (6: at most
; 16 blocks). n = 0 is ignored; the words of a longer one are taken and dropped.
; Chip to host (PUSH): each block received, [10] first block of a frame, [9:2] the byte,
; [1] EOM, [0] the ACK bit as sampled (0: acknowledged, for a frame to one device). Each
; frame sent: 0x40000000 acknowledged (a broadcast: not refused); after RETRIES
; retransmissions, 0x40000001 not acknowledged or disturbed, 0x40000002 arbitration lost.
; A block that finds the host's mailbox full is dropped with the rest of its frame: waiting
; for the host would lose them too, and the bus with them.

.default CTX, 0
.default PIN, 0
.default LA, 4                              ; logical address: frames to it are acknowledged
.default RETRIES, 4
.default CLK_KHZ, 25000
.assert CLK_KHZ >= 152, a clock of 152 kHz or more for a CHECKED certificate
.default TB, 0xB0                           ; tape: 35 words
.equ C, 1 << PIN
.equ MS, CLK_KHZ                            ; ticks per millisecond
.equ T_SL, 37 * MS // 10                    ; start bit: low 3.7 ms
.equ T_ST, 45 * MS // 10                    ;   4.5 ms
.equ T_1L, 6 * MS // 10                     ; a 1: low 0.6 ms
.equ T_0L, 15 * MS // 10                    ; a 0: low 1.5 ms
.equ T_BIT, 24 * MS // 10                   ; a bit: 2.4 ms
.equ T_SA, 105 * MS // 100                  ; sample point: 1.05 ms
.equ R_SLMIN, 35 * MS // 10                 ; receive windows, from the edge as seen
.equ R_SLMAX, 39 * MS // 10 + 12
.equ R_STMIN, 43 * MS // 10
.equ R_STMAX, 47 * MS // 10 + 12
.equ R_HI, 175 * MS // 100 + 12
.equ R_BMIN, 205 * MS // 100
.equ R_BMAX, 275 * MS // 100 + 12
.equ ALEAD, 48                              ; edge seen to the acknowledgement drive
.equ LEAD, 16                               ; RDTIME to the start bit: 3 instructions
.equ LAW, TB                                ; logical address
.equ CNT, TB + 1                            ; bytes of the frame to send (0: none)
.equ TRY, TB + 2                            ; retries made
.equ BUF, TB + 3                            ; the frame to send, one byte per word (31: what
.equ HT, TB + 34                            ;   [4:0] can ask for); when the host word was taken
.equ T_ERR, 36 * MS // 10                   ; error notification: low 3.6 ms (7.4)

.entry CTX, main
.own   PIN, CTX
.od    PIN

main:
    ADDT  20
    EMIT  C, C, C            ; released
    MOVI  r0, LA
    MOVI  r3, 0
    STT   r0, r3, LAW
    STT   r3, r3, CNT
; ---- wait for a free bus: released, then quiet for the signal free time
free5:
    CALL  high
    ADDT  5 * T_BIT
wfree:
    WAITP C, 0               ; a falling edge, or the bus free until tmr
    JZ    rx
    MOVI  r3, 0
    LDT   r0, r3, CNT
    MOV   r0, r0
    JNZ   tx                 ; a frame to send, and the bus is free
    RXREADY
    JNZ   host
    ADDT  MS                 ; still free: look again in 1 ms
    JMP   wfree
free3:
    CALL  high
    ADDT  3 * T_BIT
    JMP   wfree
free7:
    CALL  high
    ADDT  7 * T_BIT
    JMP   wfree
high:                        ; wait until our events are done and the line is released;
    WAITT                    ; tmr = that moment (tmr was the last event's deadline)
    ADDT  0xFFFFFF
    WAITP C, C
    RDTIME r1
    SETT  r1
    RET

; ---- a host word: a new logical address, or a frame to send
host:
    RDTIME r1                ; the bus has been free for the signal free time until now
    STT   r1, r3, HT         ; (r3 = 0)
    POP   r0
    MOV   r2, r0
    SHL   r2, 1              ; C = [31]
    JNC   load
    MOVI  r2, 15
    AND   r0, r2
    STT   r0, r3, LAW
    JMP   wfree
load:
    MOVI  r2, 31
    AND   r0, r2             ; n bytes
    JZ    wfree
    STT   r3, r3, TRY        ; retries made: none
    MOVI  r2, 0
lbyte:
    POP   r1
    STT   r1, r2, BUF
    ADDI  r2, 1
    CMP   r2, r0
    JNZ   lbyte
    CMPI  r0, 17
    JNC   free5              ; over 16 bytes: dropped
    STT   r0, r3, CNT
    RDTIME r1                ; loaded within 1 ms: the bus cannot have carried a frame
                             ;   unseen (a start bit is low 3.5 ms), so the free time
    LDT   r2, r3, HT         ;   counted before still holds (Table 4: the next frame
    SUB   r1, r2             ;   within 7-10 or 5-7 bit periods, not 5 more)
    CMPI  r1, MS
    JC    wfree
    JMP   free5              ; slower: the bus may have been busy meanwhile

; ---- receive. r0 = the block, r1 = the falling edge of the current bit (as seen),
; r3 = [1] first block, [0] the frame is to us
rx:
    RDTIME r1
    SETT  r1
    ADDT  R_SLMIN
    WAITP C, C               ; rises before 3.5 ms: not a start bit
    JZ    free5
    SETT  r1
    ADDT  R_SLMAX
    WAITP C, C               ; ... but by 3.9 ms
    JNZ   free5
sthi:
    SETT  r1
    ADDT  R_STMIN
    WAITP C, 0               ; the first bit: not before 4.3 ms
    JZ    free5
    SETT  r1
    ADDT  R_STMAX
    WAITP C, 0               ; ... but by 4.7 ms
    RDTIME r1
    JNZ   free5
rfirst:
    MOVI  r3, 2
    MOVI  r0, 1              ; a leading 1: after 8 bits, EOM and ACK it is [10], "first"
rblk:
    LDLC  8
rbit:
    SETT  r1
    ADDT  T_SA
    SAMPLE PIN, MSB
    GETI  r2
    SHL   r0, 1
    OR    r0, r2
    CALL  edge
rnext:
    DJNZ  rbit
    TSTI  r3, 2              ; the header block: is the frame to us?
    JZ    reom
    MOV   r2, r0
    SHL   r2, 28
    SHR   r2, 28             ; destination
    CMPI  r2, 15
    JZ    reom               ; broadcast: never driven
    LDSH  r0                 ; (sh keeps the byte)
    MOVI  r0, 0
    LDT   r0, r0, LAW
    CMP   r2, r0
    STSH  r0
    JNZ   reom
    ADDI  r3, 1
reom:                        ; r1 = the EOM bit's edge
    SETT  r1
    ADDT  T_SA
    SAMPLE PIN, MSB
    GETI  r2
    SHL   r0, 1
    OR    r0, r2             ; byte << 1 | EOM
    CALL  edge
    SETT  r1                 ; the ACK bit
    TSTI  r3, 1
    JZ    rnoack
    ADDT  ALEAD
    EMIT  C, 0, C            ; acknowledge: hold it low until 1.5 ms
    ADDT  T_SA - ALEAD
    SAMPLE PIN, MSB
    ADDT  T_0L - T_SA
    EMIT  C, C, C
    WAITT                    ; (released: an error notification may follow it)
    JMP   rack
rnoack:
    ADDT  T_SA
    SAMPLE PIN, MSB
rack:
    GETI  r2
    SHL   r0, 1
    OR    r0, r2             ; byte << 2 | EOM << 1 | ACK
    TSTI  r3, 2
    JZ    rpush
    MOVI  r2, 1              ; the first block is over
    AND   r3, r2
rpush:
    TXREADY
    JZ    free5              ; no room: the rest of the frame goes with it
    PUSH  r0
    TSTI  r0, 2
    JNZ   free5              ; EOM: the frame is over
    CALL  edge               ; the next block
    MOVI  r0, 0
    JMP   rblk
rerr:                        ; 7.4: a period between falling edges shorter than a bit. A
    RDTIME r1                ; follower notifies it by holding the line low 1.5 nominal
    SETT  r1                 ; bit periods (1.4-1.6), from the early edge as seen; the
    ADDT  ALEAD              ; initiator stops and retries
    EMIT  C, 0, C
    ADDT  T_ERR - ALEAD
    EMIT  C, C, C
    JMP   free5

edge:                        ; the bit at r1 ends its low part, and the next one starts in
    SETT  r1                 ; its window: r1 = that edge. Otherwise the frame is dropped
    ADDT  R_HI               ; (no return)
    WAITP C, C
    JNZ   free5
    SETT  r1
    ADDT  R_BMIN
    WAITP C, 0
    JZ    rerr               ; a falling edge too soon: a line error
    SETT  r1
    ADDT  R_BMAX
    WAITP C, 0
    RDTIME r1
    JNZ   free5
    RET

; ---- send the frame in BUF: start bit, then blocks; every edge an event
tx:
    RDTIME r1
    ADDI  r1, LEAD
    SETT  r1
    EMIT  C, 0, C            ; start bit
    ADDT  T_SL
    EMIT  C, C, C
    SETT  r1
    ADDT  T_ST - (T_BIT - T_0L)   ; (txbit adds the 0.9 ms back)
    MOVI  r2, 0              ; block index
    MOVI  r3, 1              ; the header's bits as sent, after a leading 1
tblock:
    LDT   r0, r2, BUF
    SHL   r0, 24
    LDSH  r0
    LDLC  8
tbit:
    CALL  txbit              ; r1 = the bit on the bus
    JZ    tlow               ; a 1 sent, a 0 sampled
    SHL   r3, 1
    OR    r3, r1
    DJNZ  tbit
    MOVI  r0, 0              ; EOM: 1 on the last block
    LDT   r1, r0, CNT
    SUB   r1, r2
    CMPI  r1, 1
    JNZ   teom
    MOVHI r0, 0x8000
teom:
    LDSH  r0
    CALL  txbit
    JZ    terr
    MOVI  r0, 0
    MOVHI r0, 0x8000
    LDSH  r0
    CALL  txbit              ; ACK, sent as a 1: r1 = 0 if a follower held it low
    MOVI  r0, 0
    LDT   r0, r0, BUF
    SHL   r0, 28
    SHR   r0, 28             ; the destination
    ADDI  r0, 1
    SHR   r0, 4              ; 1 for a broadcast (15), else 0
    CMP   r0, r1             ; to one device: acknowledged if 0; broadcast: refused if 0
    JNZ   nack
    ADDI  r2, 1
    MOVI  r0, 0
    LDT   r0, r0, CNT
    CMP   r2, r0
    JNZ   tblock
    MOVI  r3, 0              ; sent
    STT   r3, r3, CNT
    MOVHI r3, 0x4000
    PUSH  r3
    JMP   free7
nack:
    MOVI  r0, 1
    CALL  retry
    JMP   free3
tlow:                        ; a 1 sent and a 0 sampled, in block r2; r3 = 1 then the bits
    RDTIME r1                ;   before: about 16 ticks after this bit's sample (tmr = its
                             ;   release, 1.5 ms)
    MOV   r0, r2
    JNZ   terr
    CMPI  r3, 16
    JNC   terr               ; past the initiator address (4 bits): not arbitration
lost:                        ; 9: arbitration lost. Stop and become a follower of the frame
    SHL   r3, 1              ;   that won: it is received from this bit on (and
    LDSH  r3                 ;   acknowledged if it is to us); ours waits for a free bus.
    MOVI  r0, 2              ; sh = 1, the header's bits so far, then the 0 that won
    CALL  retry              ; (keeps r1)
    MOVI  r2, T_SA + 16
    SUB   r1, r2             ; this bit's falling edge, as the receiver would have seen it
    STSH  r0
    MOVI  r3, 2              ; the first block
    WAITT                    ; our own release of this bit leaves the queue first
    CALL  edge               ; its end, and the next bit's edge
    JMP   rnext              ; lc still counts this block's bits
terr:                        ; 7.1: a low while sending a 1 after arbitration, such as a
    MOVI  r0, 1              ;   follower's error notification (7.4): the frame failed,
    CALL  retry              ;   retried after 3 free bit periods
    JMP   free3
retry:                       ; one retry more; after RETRIES, report r0 and drop the frame
    MOVI  r3, 0              ; (r1 is kept)
    LDT   r2, r3, TRY
    CMPI  r2, RETRIES
    JNC   rgive
    ADDI  r2, 1
    STT   r2, r3, TRY
    RET
rgive:
    STT   r3, r3, CNT
    MOVHI r0, 0x4000
    PUSH  r0
    RET

txbit:                       ; the next bit of sh, 0.9 ms after tmr (the previous bit's
    ADDT  T_BIT - T_0L       ; release); returns with tmr at this bit's release (1.5 ms),
    EMIT  C, 0, C            ; r1 = the bus bit, Z = 1 if a 1 was sent and a 0 sampled
    ADDT  T_1L
    EMITX C, MSB, C          ; 0.6 ms: a 1 releases the line, a 0 holds it; C = the bit
    ADDT  T_SA - T_1L
    SAMPLE PIN, MSB
    ADDT  T_0L - T_SA
    EMIT  C, C, C            ; 1.5 ms: released
    JC    tone
    GETI  r1                 ; r1 = 0, the bit sent (and the sample cleared)
    CMPI  r1, 1              ; Z = 0
    RET
tone:
    GETI  r1                 ; r1 = the bus; Z = 1 if the line was low
    RET
