; CAN 2.0A and 2.0B receiver on the line unit: every frame on the bus, standard and
; extended identifiers, checked by CRC-15 and handed to the host. A listening node
; (as a bus analyser in listen-only mode: it never acknowledges; another node must).
; Context 1, RXD on pin 1 (from a transceiver); no pin is driven, so a transmitter in
; another context (can_tx.asm) can share the bus.
;
; The line unit does the bit work (19-LINE-UNIT): a hard sync on the start-of-frame
; edge after RIDLE recessive bits, a resync on every recessive-to-dominant edge (`fall`),
; one sample per bit at SP, and destuffing (a complement after five equal bits). Every
; stored bit also goes through the line unit's CRC-15 register (Bosch CAN 2.0 part B 3.2.1:
; polynomial 0x4599). The reception ends at the first stuffing violation, which in a good
; frame is the sixth recessive bit: the ACK delimiter and five of the seven end-of-frame
; bits. Firmware re-arms the receiver into the other of two buffers at once, before
; anything else, then reads the frame's length from its DLC and checks its CRC from the
; register the reception left: a good frame leaves the CRC of the fixed tail stored after
; its CRC field (table TAILT below), so no second pass over the bits is needed. Only then
; does it parse and push, so the host may drain slowly; a frame that arrives while the
; receiver is not armed is missed, never corrupted. Bosch CAN 2.0 part B 3.2.5: a node
; may start a frame in the first bit after the three-bit intermission. The re-arm is quick
; enough for that at every bit rate: frames back to back at three bits of intermission,
; from senders at nominal and 1.58% fast or slow (part B 9's widest tolerance), are all
; read from 11 ticks a bit (10 loses one from the fast sender); the assert below keeps a
; tick of margin. At 25 MHz that is any rate up to 1 Mbit/s.
;
; Host (PUSH): per good frame, word 0 = [31] extended, [30] remote, [28:0] identifier;
; word 1 = DLC; then the data bytes (none for a remote frame or DLC 0, one word for DLC
; 1-4, two for 5-8), byte 0 in [31:24]. A frame that fails its CRC: one word, 0x20000000.
; Bit rate KBPS (default 250 kbit/s) from CLK_KHZ, sample point 75%.

.default CTX, 1
.default RX, 1
.default KBPS, 250
.default CLK_KHZ, 25000
.default RIDLE, 1                           ; recessive bits before a start of frame
.default TB, 0xC0                           ; tape: 24 words
.equ PI, CLK_KHZ // KBPS                    ; bit period, whole ticks
.equ PF, (CLK_KHZ % KBPS) * 256 // KBPS     ;   and 1/256 tick
.equ SP, PI * 3 // 4                        ; sample point
.assert PI >= 12, "can_rx reads frames at Bosch's three-bit intermission from 12 ticks a bit"
.equ W0, (RX << 6) | (5 << 12) | (1 << 15)  ; receive pin, MSB first, stuff after 5 equal bits
.equ W1, PI | (PF << 12) | (SP << 20)
.equ W2, 0x8B32 | (1 << 19) | (RIDLE << 21) ; CRC-15 left-aligned, resync on falling edges
.equ CFG, TB
.equ BUFA, TB + 3                           ; two buffers of four words (128 bits)
.equ BUFB, TB + 7
.equ MASKT, TB + 11                         ; data word masks for 0-4 bytes
.equ TAILT, TB + 16                         ; the CRC register a good frame leaves, by tail

.entry CTX, main
.tape  CFG, W0, W1, W2
.tape  MASKT, 0, 0xFF000000, 0xFFFF0000, 0xFFFFFF00, 0xFFFFFFFF
; Every stored bit is a CRC bit, so at the end of a good frame the register holds the CRC
; of the tail stored after the CRC field (it was 0 there). Bosch CAN 2.0 part B 3.2.1:
; the CRC delimiter, ACK slot, ACK delimiter and end of frame are fixed form and
; unstuffed, but the line unit destuffs on, and stops at the first violation. With the
; ACK slot dominant the tail is 1011111 (the fifth end-of-frame bit is the violation);
; otherwise it is all ones, 1 to 6 bits (6: an ACK 0 dropped as the stuff bit after five
; 1s). 0xFFFF for an empty tail, which no register value matches (crc[16] is always 0 for
; CRC-15).
.tape  TAILT, 0xFFFF, 0x8B32, 0x1664, 0xA7FA, 0x4FF4, 0x14DA, 0xA286, 0xF350

main:
    MOVI  r0, CFG
    MOVHI r0, 0x3000
    LINE  r0                 ; CONFIG: this context owns the line unit
    MOVI  r3, BUFB
    CALL  arm                ; r3 = the buffer receiving
wait:
    ADDT  0xFFFFFF
    GETL  r1                 ; a reception ended: cause, bits stored, the live CRC
    JNZ   wait
    CALL  arm                ; at once: the next frame goes to the other buffer
    MOVI  r0, BUFA + BUFB
    SUB   r0, r3             ; r0 = this frame's buffer
    LDSH  r0                 ; (kept in sh while r0 holds stream words)
    MOV   r2, r1
    SHL   r2, 4
    SHR   r2, 29
    CMPI  r2, 1              ; cause VIOL: the end of a frame
    JNZ   wait
    LDT   r0, r0, 0          ; stream bits 0-31: SOF, identifier, ...
    MOV   r2, r0
    SHR   r2, 18             ; [0] IDE, [1] RTR of a standard frame
    TSTI  r2, 1
    JNZ   lext
    TSTI  r2, 2
    JNZ   lsrem
    MOVI  r2, 34             ; standard: SOF to CRC is 19 + 8n + 15 bits
    SHR   r0, 13             ; DLC in [3:0]
    JMP   ldlc
lsrem:
    MOVI  r2, 34             ; a remote frame has no data
    JMP   lhave
lext:
    STSH  r0
    LDT   r0, r0, 1          ; bits 32-63: RTR, r1, r0, DLC (35-38)
    SHL   r0, 1              ; C = RTR
    JC    lerem
    MOVI  r2, 54             ; extended: 39 + 8n + 15 bits
    SHR   r0, 26             ; DLC in [3:0]
    JMP   ldlc
lerem:
    MOVI  r2, 54
    JMP   lhave
ldlc:
    SHL   r0, 28
    SHR   r0, 28
    CMPI  r0, 9
    JC    l8
    MOVI  r0, 8              ; DLC 9-15 mean 8 bytes
l8: SHL   r0, 3
    ADD   r2, r0
lhave:                       ; r2 = bits from SOF to the end of the CRC
    MOV   r0, r1
    SHL   r0, 7
    SHR   r0, 23             ; bits stored
    SUB   r0, r2             ; the tail stored after the CRC field (C: none, or short)
    JC    wait               ; shorter than its own DLC says: not a frame
    CMPI  r0, 8
    JNC   bad                ; no CAN frame stores 8 or more bits after its CRC
    LDT   r0, r0, TAILT      ; the CRC register a good frame leaves with this tail
    SHL   r1, 16
    SHR   r1, 16             ; the CRC register (crc[31:16])
    CMP   r1, r0
    JNZ   bad
    STSH  r0                 ; r0 = this frame's buffer
    JMP   good
bad:
    MOVI  r1, 0
    MOVHI r1, 0x2000
    PUSH  r1                 ; CRC error
    JMP   wait

good:
    LDT   r1, r0, 0
    MOV   r2, r1
    SHR   r2, 18
    TSTI  r2, 1
    JNZ   pext
    MOV   r2, r1             ; standard: identifier = W0[31:20] (SOF is 0)
    SHR   r2, 20
    SHR   r1, 13             ; [6] RTR, [3:0] DLC
    TSTI  r1, 0x40
    JZ    sdat
    MOVHI r2, 0x4000         ; remote
    PUSH  r2
    SHL   r1, 28
    SHR   r1, 28
    PUSH  r1
    JMP   wait
sdat:
    PUSH  r2
    SHL   r1, 28
    SHR   r1, 28
    PUSH  r1
    CALL  clip               ; sh = bytes; Z if none
    JZ    wait
    CMPI  r1, 5
    JC    s1
    CALL  sw0
    LDT   r1, r0, 1          ; bytes 4-7: W1 << 19 | W2 >> 13
    SHL   r1, 19
    LDT   r2, r0, 2
    SHR   r2, 13
    OR    r1, r2
    STSH  r2
    LDT   r2, r2, MASKT - 4
    AND   r1, r2
    PUSH  r1
    JMP   wait
s1: CALL  sw0
    JMP   wait
sw0:                         ; bytes 0-3: W0 << 19 | W1 >> 13
    LDT   r1, r0, 0
    SHL   r1, 19
    LDT   r2, r0, 1
    SHR   r2, 13
    JMP   w0out

pext:                        ; extended: identifier = W0[30:20] << 18 | W0[17:0]
    MOV   r2, r1
    SHR   r2, 20
    SHL   r2, 18
    SHL   r1, 14
    SHR   r1, 14
    OR    r2, r1
    MOVI  r1, 0
    MOVHI r1, 0x8000
    OR    r2, r1
    LDT   r1, r0, 1
    SHL   r1, 1              ; C = RTR
    JNC   edat
    MOVI  r1, 0
    MOVHI r1, 0x4000
    OR    r2, r1
    PUSH  r2
    LDT   r1, r0, 1
    SHL   r1, 3
    SHR   r1, 28             ; DLC = W1[28:25]
    PUSH  r1
    JMP   wait
edat:
    PUSH  r2
    LDT   r1, r0, 1
    SHL   r1, 3
    SHR   r1, 28
    PUSH  r1
    CALL  clip
    JZ    wait
    CMPI  r1, 5
    JC    e1
    CALL  ew0
    LDT   r1, r0, 2          ; bytes 4-7: W2 << 7 | W3 >> 25
    SHL   r1, 7
    LDT   r2, r0, 3
    SHR   r2, 25
    OR    r1, r2
    STSH  r2
    LDT   r2, r2, MASKT - 4
    AND   r1, r2
    PUSH  r1
    JMP   wait
e1: CALL  ew0
    JMP   wait
ew0:                         ; bytes 0-3: W1 << 7 | W2 >> 25
    LDT   r1, r0, 1
    SHL   r1, 7
    LDT   r2, r0, 2
    SHR   r2, 25
w0out:                       ; the first data word, bytes past the DLC cleared
    OR    r1, r2
    STSH  r2
    CMPI  r2, 5
    JNC   w0all
    LDT   r2, r2, MASKT
    AND   r1, r2
w0all:
    PUSH  r1
    RET

clip:                        ; r1 = DLC: sh = r1 = data bytes (DLC 9-15 mean 8), Z if 0
    CMPI  r1, 9
    JC    clipped
    MOVI  r1, 8
clipped:
    LDSH  r1
    MOV   r1, r1
    RET

arm:                         ; RECV into the buffer that is not r3, which becomes r3
    CMPI  r3, BUFA           ; (two paths, so that each LINE operand is a constant)
    JZ    armb
    MOVI  r2, (16 << 8) | BUFA
    MOVHI r2, 0x1000         ; RECV, limit 16 bytes
    MOVI  r3, BUFA
    LINE  r2
    RET
armb:
    MOVI  r2, (16 << 8) | BUFB
    MOVHI r2, 0x1000
    MOVI  r3, BUFB
    LINE  r2
    RET
